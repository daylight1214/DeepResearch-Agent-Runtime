"""离线比较真实旧/新 Researcher 调度函数；不调用模型、搜索或网络。

每个场景重复 AB/BA 配对，复用依赖和夹具规格，但重建工具、计数器和 Runtime。
原始记录保留失败；固定 settle 窗口与 finally 清理防止跨轮污染。
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import hashlib
import importlib.metadata
import json
import math
import platform
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Literal

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.types import Command
from open_deep_research.configuration import Configuration
from open_deep_research.runtime import ToolRuntime

BASELINE = "be9e0f3"
CANARY = "SYNTHETIC_CANARY_NOT_A_REAL_SECRET_70614"
SCENARIOS = (
    "normal_equal_capacity", "bounded_concurrency", "unknown_mixed",
    "invalid_args_mixed", "execution_error_mixed", "timeout_mixed", "parent_cancel",
)
PARAMETERS = {
    "healthy_sleep_seconds": .005, "slow_sleep_seconds": .03,
    "execution_deadline_seconds": .01, "watchdog_seconds": .5,
    "settle_seconds": .05, "normal_count": 8, "mixed_healthy_count": 3,
    "bounded_max_concurrency": 2, "equal_max_concurrency": 8,
    "cancel_after_entered_count": 4,
}


def extract(source: str) -> tuple[ast.Module, str]:
    """提取调度函数及历史包装（若有），不为精简后的版本补造函数。"""
    tree = ast.parse(source)
    nodes = [n for n in tree.body if isinstance(n, ast.AsyncFunctionDef)
             and n.name in {"execute_tool_safely", "researcher_tools"}]
    if not any(node.name == "researcher_tools" for node in nodes) or len(nodes) not in {1, 2}:
        raise RuntimeError("Expected researcher_tools and at most one historical wrapper")
    selected = "\n\n".join(ast.get_source_segment(source, n) for n in nodes)
    return ast.Module(body=nodes, type_ignores=[]), selected


def digest(value: str | bytes) -> str:
    """生成复现实验所需的 SHA256，不读取环境变量或凭据。"""
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


class Fixture:
    """每次 trial 独享的异步工具与生命周期探针，不把探针时间算作收益。"""

    def __init__(self, scenario: str):
        self.scenario = scenario
        self.active = self.peak = 0
        self.started: list[str] = []
        self.completed: list[str] = []
        self.cancelled: list[str] = []
        self.entered = asyncio.Event()
        self.calls: list[dict] = []
        self.tools = []
        self.healthy_ids: list[str] = []
        self.expected_error = None
        self.bad_id = None
        count = 8 if scenario in SCENARIOS[:2] else 4 if scenario == "parent_cancel" else 3
        for i in range(count):
            name = f"healthy_{i}"
            self.healthy_ids.append(name)
            self.add(name, .03 if scenario == "parent_cancel" else .005)
        errors = {"unknown_mixed": "unknown_tool", "invalid_args_mixed": "invalid_arguments",
                  "execution_error_mixed": "execution_error", "timeout_mixed": "timeout",
                  "timeout_mixed_relaxed": "timeout"}
        if scenario in errors:
            self.expected_error = errors[scenario]
            self.bad_id = "bad"
            if scenario == "unknown_mixed":
                # 旧版先遍历工具名再 gather；未知名称放首位，避免生成无人 await 的协程。
                self.calls.insert(0, {"name": "missing", "id": "bad", "args": {}})
            else:
                self.add("bad", .3 if scenario == "timeout_mixed_relaxed" else .03 if scenario == "timeout_mixed" else .005,
                         raises=scenario == "execution_error_mixed")
                if scenario == "invalid_args_mixed":
                    self.calls[-1]["args"] = {"value": "not-an-integer"}

    def add(self, name: str, delay: float, raises: bool = False):
        """构造带真实 Pydantic 参数校验的 LangChain StructuredTool。"""
        async def invoke(value: int) -> str:
            """Return the deterministic fixture result for an integer input."""
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.started.append(name)
            if self.scenario != "parent_cancel" or len(self.started) >= 4:
                self.entered.set()
            try:
                await asyncio.sleep(delay)
                if raises:
                    raise RuntimeError(CANARY)
                self.completed.append(name)
                return f"ok:{name}:{value}"
            except asyncio.CancelledError:
                self.cancelled.append(name)
                raise
            finally:
                # 无论成功、异常、超时还是取消，都验证资源计数能归零。
                self.active -= 1

        self.tools.append(StructuredTool.from_function(coroutine=invoke, name=name,
                                                       description="Deterministic offline fixture"))
        self.calls.append({"name": name, "id": name, "args": {"value": 1}})


async def trial(tree: ast.Module, variant: str, scenario: str, repeat: int, position: int):
    """运行一个独立批次；同时记录节点返回和固定观察窗口后的健康工具完成情况。"""
    fixture = Fixture(scenario)

    async def get_all_tools(_):
        """仅替换工具发现，真实工具调用、Schema 验证、调度函数均执行。"""
        return fixture.tools

    namespace = {
        "asyncio": asyncio, "Literal": Literal, "Configuration": Configuration,
        "ToolRuntime": ToolRuntime, "ToolMessage": ToolMessage, "Command": Command,
        "ResearcherState": dict, "RunnableConfig": dict, "get_all_tools": get_all_tools,
        # 本实验 AIMessage 不包含 native search；不测提供方执行的 native 工具。
        "openai_websearch_called": lambda _: False,
        "anthropic_websearch_called": lambda _: False,
    }
    exec(compile(tree, f"<dispatch:{variant}>", "exec"), namespace)
    config = {"configurable": {
        "max_react_tool_calls": 3,
        "tool_timeout_seconds": .1 if scenario == "timeout_mixed_relaxed" else .01 if scenario == "timeout_mixed" else .5,
        "tool_max_concurrency": 2 if scenario == "bounded_concurrency" else 8,
    }}
    state = {"researcher_messages": [AIMessage(content="", tool_calls=fixture.calls)],
             "tool_call_iterations": 1}
    before_tasks = asyncio.all_tasks()
    command = None
    exception_type = None
    propagated_cancel = False
    watchdog_expired = False
    started = perf_counter()
    batch = asyncio.create_task(namespace["researcher_tools"](state, config))
    try:
        if scenario == "parent_cancel":
            # 确认工具确实进入 await，再取消父节点，避免调度尚未开始就计为通过。
            await asyncio.wait_for(fixture.entered.wait(), timeout=.5)
            batch.cancel()
        command = await asyncio.wait_for(batch, timeout=1 if scenario == "timeout_mixed_relaxed" else .5)
    except asyncio.CancelledError:
        propagated_cancel = True
        exception_type = "CancelledError"
    except asyncio.TimeoutError:
        watchdog_expired = True
        exception_type = "WatchdogTimeout"
    except Exception as exc:
        # 不记录任意异常原文；泄露判断只针对模型可见的 ToolMessage 内容。
        exception_type = type(exc).__name__
    finally:
        dispatch_ms = (perf_counter() - started) * 1000
        await asyncio.sleep(.05)
        active_after_settle = fixture.active
        remaining = [t for t in asyncio.all_tasks() - before_tasks
                     if t is not asyncio.current_task() and not t.done()]
        for pending in remaining:
            pending.cancel()
        if remaining:
            await asyncio.gather(*remaining, return_exceptions=True)
    observed_ms = (perf_counter() - started) * 1000
    messages = command.update.get("researcher_messages", []) if command is not None else []
    by_id = {m.tool_call_id: m for m in messages}
    delivered = sum(name in by_id and by_id[name].content == f"ok:{name}:1"
                    for name in fixture.healthy_ids)
    completed = sum(name in fixture.completed for name in fixture.healthy_ids)
    classified = None
    actual_code = None
    if fixture.expected_error:
        bad = by_id.get("bad")
        if bad:
            try:
                actual_code = json.loads(bad.content).get("error", {}).get("code")
            except (ValueError, AttributeError, TypeError):
                pass
        classified = actual_code == fixture.expected_error and bad.status == "error" if bad else False
    leak = any(CANARY in str(m.content) for m in messages)
    bound_violated = fixture.peak > 2 if scenario == "bounded_concurrency" else None
    contract = (command is not None and len(messages) == len(fixture.calls)
                and delivered == len(fixture.healthy_ids) and not leak
                and (classified if classified is not None else True)
                and not bound_violated and fixture.active == 0 and active_after_settle == 0)
    if scenario == "parent_cancel":
        contract = propagated_cancel and fixture.active == 0 and active_after_settle == 0
    return {
        "variant": variant, "scenario": scenario, "repeat": repeat, "position": position,
        "dispatch_ms": dispatch_ms, "observation_ms": observed_ms,
        "node_returned": command is not None, "node_exception_type": exception_type,
        "watchdog_expired": watchdog_expired, "cancel_propagated": propagated_cancel,
        "peak": fixture.peak, "bound_violated": bound_violated,
        "active_after_settle": active_after_settle, "active_end": fixture.active,
        "cleanup_cancelled_task_count": len(remaining), "started": fixture.started,
        "completed": fixture.completed, "cancelled": fixture.cancelled,
        "healthy_count": len(fixture.healthy_ids), "healthy_completed": completed,
        "healthy_delivered": delivered, "healthy_completion_ratio": completed / len(fixture.healthy_ids),
        "expected_error_code": fixture.expected_error, "actual_error_code": actual_code,
        "correctly_classified": classified, "canary_leaked": leak,
        "expected_contract_met": bool(contract), "config": config,
        "calls": fixture.calls, "outputs": [{"id": m.tool_call_id, "status": m.status,
                                                "content": m.content} for m in messages],
    }


def percentiles(values):
    """nearest rank：排序后取 ceil(p*n)-1；空分组返回 null，不能以零替代。"""
    values = sorted(values)
    return {"n": len(values), "p50": values[math.ceil(.5 * len(values)) - 1] if values else None,
            "p95": values[math.ceil(.95 * len(values)) - 1] if values else None}


def summarize(rows, scenarios=SCENARIOS):
    """按场景与版本分组；契约成功/失败的耗时独立统计，不混成一个延迟收益。"""
    result = {}
    for scenario in scenarios:
        result[scenario] = {}
        for variant in ("A_baseline", "B_runtime"):
            group = [r for r in rows if r["scenario"] == scenario and r["variant"] == variant]
            applicable = [r for r in group if r["correctly_classified"] is not None]
            result[scenario][variant] = {
                "n": len(group), "node_returned_count": sum(r["node_returned"] for r in group),
                "contract_met_count": sum(r["expected_contract_met"] for r in group),
                "healthy_completion_ratio": sum(r["healthy_completed"] for r in group) / sum(r["healthy_count"] for r in group),
                "healthy_delivery_ratio": sum(r["healthy_delivered"] for r in group) / sum(r["healthy_count"] for r in group),
                "classification_count": sum(r["correctly_classified"] for r in applicable),
                "classification_denominator": len(applicable),
                "canary_leak_count": sum(r["canary_leaked"] for r in group),
                "canary_leak_denominator": len(group) if scenario == "execution_error_mixed" else 0,
                "bound_violation_count": sum(bool(r["bound_violated"]) for r in group),
                "bound_violation_denominator": len(group) if scenario == "bounded_concurrency" else 0,
                "peak_min": min(r["peak"] for r in group), "peak_max": max(r["peak"] for r in group),
                "active_end_max": max(r["active_end"] for r in group),
                "active_after_settle_max": max(r["active_after_settle"] for r in group),
                "exception_counts": dict(Counter(r["node_exception_type"] for r in group if r["node_exception_type"])),
                "dispatch_ms_contract_success": percentiles([r["dispatch_ms"] for r in group if r["expected_contract_met"]]),
                "dispatch_ms_contract_failure": percentiles([r["dispatch_ms"] for r in group if not r["expected_contract_met"]]),
                "dispatch_ms_node_returned": percentiles([r["dispatch_ms"] for r in group if r["node_returned"]]),
                "dispatch_ms_node_not_returned": percentiles([r["dispatch_ms"] for r in group if not r["node_returned"]]),
                "observation_ms": percentiles([r["observation_ms"] for r in group]),
            }
    return result


async def main():
    """记录源码、依赖与夹具参数后执行；输出只含确定性夹具和虚构 canary。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=30)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "logs/experiments/tools")
    parser.add_argument("--supplemental", action="store_true",
                        help="只执行独立计时校准与放宽 deadline 补充实验，不覆盖原420条结果")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    out = args.output_dir
    out.mkdir(parents=True, exist_ok=True)
    # 原始实验数据不可被复现命令覆盖；补充实验也保护自己的独立证据。
    protected = ["supplemental_raw.jsonl", "supplemental_summary.json", "timer_calibration.json"] if args.supplemental else ["raw.jsonl", "summary.json"]
    if any((out / name).exists() for name in protected):
        parser.error("Existing experiment evidence is preserved; choose a fresh --output-dir")
    relative = "src/open_deep_research/deep_researcher.py"
    old = subprocess.check_output(["git", "show", f"{BASELINE}:{relative}"], cwd=ROOT).decode("utf-8")
    current = (ROOT / relative).read_text(encoding="utf-8-sig")
    trees = {}
    sources = {}
    for name, source in (("A_baseline", old), ("B_runtime", current)):
        trees[name], snippet = extract(source)
        sources[name] = {"full_file_sha256": digest(source), "selected_functions_sha256": digest(snippet),
                         "selected_functions": snippet}
    paths = [ROOT / "scripts/benchmark_tools.py", ROOT / "src/open_deep_research/configuration.py",
             *sorted((ROOT / "src/open_deep_research/runtime").rglob("*.py"))]
    metadata = {
        "started_utc": datetime.now(timezone.utc).isoformat(), "baseline_commit": BASELINE,
        "head_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT).decode().strip(),
        "python": sys.version, "platform": platform.platform(), "repeats": args.repeats,
        "parameters": PARAMETERS, "sources": sources,
        "shared_source_sha256": {p.relative_to(ROOT).as_posix(): digest(p.read_bytes()) for p in paths},
        "dependencies": {d.metadata["Name"]: d.version for d in importlib.metadata.distributions() if d.metadata["Name"]},
        "scope": "Only two dispatch functions differ; current Configuration/dependencies shared. Offline synthetic async tools; no LLM or network.",
        "ordering": "For every scenario repeat: even AB, odd BA; fresh fixture and Runtime per trial.",
        "percentile_method": "nearest rank: sorted[ceil(p*n)-1]; empty group=null",
        "time_scope": "dispatch_ms includes invocation and cancel propagation, excludes fixture creation and fixed settle/cleanup; observation_ms includes dispatch + settle + cleanup",
    }
    scenarios = SCENARIOS
    raw_name, summary_name = "raw.jsonl", "summary.json"
    if args.supplemental:
        # 补充实验明确更换输出文件；原始失败既不覆盖也不并入补充成功率。
        scenarios = ("timeout_mixed_relaxed",)
        raw_name, summary_name = "supplemental_raw.jsonl", "supplemental_summary.json"
        metadata["parameters"] = {**PARAMETERS, "slow_sleep_seconds": .3,
                                   "execution_deadline_seconds": .1, "watchdog_seconds": 1}
        metadata["scope"] += " Post-hoc relaxed deadline experiment; original 10ms criterion unchanged."
        durations = []
        for _ in range(100):
            started = perf_counter()
            await asyncio.sleep(.005)
            durations.append((perf_counter() - started) * 1000)
        calibration = {
            "recorded_utc": datetime.now(timezone.utc).isoformat(),
            "requested_sleep_seconds": .005, "actual_ms": durations,
            "statistics_ms": {**percentiles(durations), "max": max(durations)},
            "monotonic_clock_info": vars(time.get_clock_info("monotonic")),
            "perf_counter_clock_info": vars(time.get_clock_info("perf_counter")),
            "event_loop_class": type(asyncio.get_running_loop()).__name__,
            "interpretation": "Empirical sleep latency; clock resolution is metadata, not a direct measurement of timer precision.",
        }
        (out / "timer_calibration.json").write_text(json.dumps(calibration, indent=2), encoding="utf-8")
    rows = []
    with (out / raw_name).open("w", encoding="utf-8") as stream:
        stream.write(json.dumps({"record_type": "metadata", **metadata}, ensure_ascii=False) + "\n")
        for scenario in scenarios:
            for repeat in range(args.repeats):
                order = ["A_baseline", "B_runtime"] if repeat % 2 == 0 else ["B_runtime", "A_baseline"]
                for position, variant in enumerate(order):
                    row = await trial(trees[variant], variant, scenario, repeat, position)
                    rows.append(row)
                    stream.write(json.dumps({"record_type": "trial", **row}, ensure_ascii=False) + "\n")
                    stream.flush()
            print(f"completed {scenario}: {args.repeats} pairs", flush=True)
    summary = {"metadata": metadata, "total_trials": len(rows), "results": summarize(rows, scenarios)}
    (out / summary_name).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"total_trials": len(rows), "summary_file": summary_name}))


if __name__ == "__main__":
    asyncio.run(main())
