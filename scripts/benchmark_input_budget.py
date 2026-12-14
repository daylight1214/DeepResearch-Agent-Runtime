"""离线重放前后压缩节点：包装开销、信息保留及超限请求是否被阻止。

模型替身记录实际收到的请求并返回固定笔记；不评估真实生成质量或精确Token。
旧节点/准备器/压缩策略从指定Git提交独立加载，不切分支、不改旧实验。
"""

import argparse
import ast
import asyncio
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableLambda

from open_deep_research import deep_researcher as workflow
from open_deep_research.runtime.context import CompressionInputBudgetError, estimate_input_tokens

if __package__:
    from .benchmark_context_baseline import InputEvidence, build_history, load_corpus
else:
    from benchmark_context_baseline import InputEvidence, build_history, load_corpus


def load_baseline(ref, folder):
    """独立加载旧准备器和执行策略，防止比较对象不小心共用新增预算逻辑。"""
    modules = {}
    hashes = {}
    for short, relative in {
        "manager": "src/open_deep_research/runtime/context/manager.py",
        "strategies": "src/open_deep_research/runtime/context/strategies.py",
        "workflow": "src/open_deep_research/deep_researcher.py",
    }.items():
        source = subprocess.check_output(["git", "show", f"{ref}:{relative}"])
        hashes[relative] = hashlib.sha256(source).hexdigest()
        path = folder / (short + ".py")
        path.write_bytes(source)
        if short == "workflow":
            tree = ast.parse(source.decode("utf-8"))
        else:
            name = "_input_budget_baseline_" + short
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            modules[short] = module
    node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "compress_research")
    namespace = dict(vars(workflow))
    namespace["prepare_compression_context"] = modules["manager"].prepare_compression_context
    namespace["compress_with_budget"] = modules["strategies"].compress_with_budget
    exec(compile(ast.Module(body=[node], type_ignores=[]), "<input-budget-baseline>", "exec"), namespace)
    return namespace["compress_research"], namespace, hashes


async def experiment(output, baseline):
    """逐条落盘，保留所有失败；输出目录必须全新，避免覆盖旧结论。"""
    output.mkdir(parents=True, exist_ok=False)
    snapshot = output / "baseline_source"
    snapshot.mkdir()
    old, namespace, hashes = load_baseline(baseline, snapshot)
    corpus = load_corpus()
    cases = {
        "short": build_history(corpus, 1),
        "repeated": build_history(corpus, 4),
        "unique_long": [HumanMessage(content=corpus["task"]), *[
            ToolMessage(content=f"独有资料{i}:" + "各不相同的证据" * 1500,
                        name="search", tool_call_id=str(i)) for i in range(3)]],
        "oversized_task": [HumanMessage(content="必须保留的任务约束" * 3000)],
        "nontext": [HumanMessage(content=[{"type": "image_url", "image_url": {"url": "https://example.org/a.png"}}])],
    }
    # 环境配置优先级高于RunnableConfig，屏蔽这两个变量使离线比较条件固定。
    import os
    environment = {key: value for key, value in os.environ.items()
                   if key not in {"COMPRESSION_INPUT_TOKEN_BUDGET", "COMPRESSION_CONTEXT_FORMAT"}}
    rows = []
    with patch.dict(os.environ, environment, clear=True):
        for case, history in cases.items():
            for version in ["before", "after"]:
                received = []
                def respond(messages):
                    received.append(messages)
                    return AIMessage(content="固定测试笔记，非真实生成效果评价。")
                model = RunnableLambda(respond)
                namespace["configurable_model"] = model
                original = [message.model_dump() for message in history]
                result, error, rejected_estimate = {}, None, None
                with patch.object(workflow, "configurable_model", model):
                    try:
                        result = await (old if version == "before" else workflow.compress_research)(
                            {"researcher_messages": history, "research_topic": corpus["task"]},
                            {"configurable": {"compression_context_format": "compact", "compression_input_token_budget": 6000}},
                        )
                    except CompressionInputBudgetError as exc:
                        error = exc.reason
                        rejected_estimate = exc.estimated_input_tokens
                estimate = rejected_estimate
                if received and case != "nontext":
                    estimate = estimate_input_tokens(received[0])
                body = "\n".join(str(message.content) for messages in received for message in messages)
                row = {"case": case, "version": version, "model_calls": len(received),
                       "estimated_input_tokens_utf8_bytes_v1": estimate, "error": error,
                       "facts_retained_in_request": sum(fact["statement"] in body for fact in corpus["facts"]) if case in {"short", "repeated"} else None,
                       "source_urls": result.get("source_urls", []),
                       "original_state_unchanged": [message.model_dump() for message in history] == original}
                rows.append(row)
                with (output / "raw.jsonl").open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    checks = {
        "all_original_states_unchanged": all(row["original_state_unchanged"] for row in rows),
        "all_fixed_facts_retained": all(row["facts_retained_in_request"] == 8 for row in rows if row["case"] in {"short", "repeated"}),
        "all_fixed_sources_retained": all(row["source_urls"] == corpus["source_urls"] for row in rows if row["case"] in {"short", "repeated"}),
        "new_over_budget_calls_blocked": all(row["model_calls"] == 0 and row["error"] for row in rows if row["version"] == "after" and row["case"] in {"unique_long", "oversized_task", "nontext"}),
        "old_over_budget_calls_observed": all(row["model_calls"] == 1 for row in rows if row["version"] == "before"),
    }
    summary = {"baseline": baseline, "baseline_hashes": hashes, "passed": all(checks.values()),
               "checks": checks, "rows": rows, "scope": "offline actual-node calls with fixed model; UTF8 estimate, no true usage or quality claims"}
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    if not summary["passed"]:
        raise SystemExit(1)


async def live_experiment(output, baseline):
    """四次AB/BA真实压缩对照；不搜索、不写报告，usage和失败均逐次保存。

只用于检查固定资料包装变化，不能代替真实长轨迹或独立语义评审。
启动需要显式--live，会产生所配置模型的API用量。
"""
    from dotenv import load_dotenv
    from open_deep_research.configuration import Configuration
    from time import perf_counter
    import os

    load_dotenv()
    output.mkdir(parents=True, exist_ok=False)
    snapshot = output / "baseline_source"
    snapshot.mkdir()
    old, _, hashes = load_baseline(baseline, snapshot)
    corpus = load_corpus()
    source_hashes = {str(path).replace("\\", "/"): hashlib.sha256(path.read_bytes()).hexdigest()
                     for path in Path("src/open_deep_research").rglob("*.py")}
    # 同一提供方、模型和输出参数；新预算在两组配置中相同，旧节点不会消费该字段。
    settings = Configuration.from_runnable_config()
    metadata = {"baseline": baseline, "baseline_hashes": hashes, "current_source_hashes": source_hashes,
                "model": settings.compression_model, "output_initial": settings.compression_model_max_tokens,
                "output_ceiling": settings.compression_max_output_tokens, "max_attempts": settings.compression_max_attempts,
                "input_estimate_budget": 6000, "scope": "four fixed-corpus compression trials only; no search/report/full research"}
    (output / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    rows = []
    with patch.dict(os.environ, {"COMPRESSION_CONTEXT_FORMAT": "compact", "COMPRESSION_INPUT_TOKEN_BUDGET": "6000"}):
        for repeat, order in enumerate([["before", "after"], ["after", "before"]], 1):
            for version in order:
                destination = output / f"{repeat}-{version}"
                destination.mkdir()
                observer = InputEvidence()
                started = perf_counter()
                result, error, reason = {}, None, None
                try:
                    result = await asyncio.wait_for(RunnableLambda(old if version == "before" else workflow.compress_research).ainvoke(
                        {"researcher_messages": build_history(corpus, 1), "research_topic": corpus["task"]},
                        {"callbacks": [observer], "metadata": {"langgraph_node": "compress_research"}},
                    ), timeout=120)
                except Exception as exc:
                    # 不落盘外部异常原文，避免鉴权错误暴露密钥。
                    error, reason = type(exc).__name__, getattr(exc, "reason", None)
                notes = result.get("compressed_research", "")
                (destination / "notes.md").write_text(notes, encoding="utf-8")
                row = {"repeat": repeat, "version": version, "error_type": error, "reason": reason,
                       "elapsed_seconds": round(perf_counter() - started, 3), "model_calls": observer.calls,
                       "usage_missing": sum(call.get("usage") is None for call in observer.calls),
                       "compression_context": result.get("compression_context"),
                       "notes_sha256": hashlib.sha256(notes.encode()).hexdigest(), "semantic_review": "pending"}
                (destination / "evidence.json").write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding="utf-8")
                with (output / "raw.jsonl").open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                rows.append(row)
                print(json.dumps({"repeat": repeat, "version": version, "error_type": error, "model_calls": len(observer.calls)}), flush=True)
    audit = {"source_unchanged": all(hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest for path, digest in source_hashes.items()),
             "calls": sum(len(row["model_calls"]) for row in rows), "trials": len(rows),
             "all_trials_completed": all(row["error_type"] is None for row in rows), "usage_missing": sum(row["usage_missing"] for row in rows)}
    (output / "audit.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    print(json.dumps(audit), flush=True)
    if not audit["source_unchanged"] or not audit["all_trials_completed"] or audit["usage_missing"]:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", default="b4df4d9")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live", action="store_true", help="显式启用四次真实压缩条件运行，会产生API用量")
    args = parser.parse_args()
    asyncio.run((live_experiment if args.live else experiment)(args.output, args.baseline))
