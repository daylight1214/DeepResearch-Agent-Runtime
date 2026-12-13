"""固定证据的上下文基线：只改变历史重复次数，生产工作流保持原样。

先测真实 Researcher 输入（仅观察一次决策，不执行其生成的工具调用），再把相同的
固定历史交给真实压缩和报告节点。该实验排除了搜索随机性，但不是完整主图端到端评估。
"""

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
from collections import Counter
from pathlib import Path
from time import perf_counter

from dotenv import load_dotenv
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool

from open_deep_research import deep_researcher as workflow
from open_deep_research.configuration import Configuration
from open_deep_research.source_policy import report_source_check, source_urls_from_messages
from open_deep_research.state import ResearchComplete


ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "tests/fixtures/context_baseline/asyncio_311.json"
VARIANTS = {"compact": 1, "repeated": 4}
CONFIG = {
    "source_allowed_domains": ["docs.python.org"], "source_min_citations": 2,
    "report_max_cjk_chars": 500, "report_max_revisions": 2,
    "research_model_max_tokens": 1024, "compression_model_max_tokens": 3072,
    "compression_max_output_tokens": 8192, "compression_max_attempts": 3,
    "final_report_model_max_tokens": 2048, "deepseek_thinking_enabled": False,
    "mcp_servers": [], "search_api": "none",
}


def load_corpus(path=CORPUS):
    """读取预先确定的事实和出处；不在看到模型结果后改评分依据。"""
    corpus = json.loads(Path(path).read_text(encoding="utf-8"))
    ids = [f["id"] for f in corpus["facts"]]
    if len(ids) != len(set(ids)) or not ids:
        raise ValueError("Corpus fact IDs must be nonempty and unique")
    return corpus


def build_history(corpus, repetitions):
    """构建完整 AI/tool 成对历史；重复只增加已有证据，不增加独有事实。

    tool_call_id 每次唯一；同组工具正文完全相同，方便精确测量重复 payload。
    源来源与事实编号在 artifact 中独立记录，不依赖模型是否在摘要里重复编号。
    """
    if not isinstance(repetitions, int) or isinstance(repetitions, bool) or repetitions < 1:
        raise ValueError("repetitions must be a positive integer")
    history = [HumanMessage(content=corpus["task"])]
    groups = sorted({f["group"] for f in corpus["facts"]})
    for turn in range(repetitions):
        for group in groups:
            facts = [f for f in corpus["facts"] if f["group"] == group]
            urls = list(dict.fromkeys(corpus["source_urls"][f["source"]] for f in facts))
            content = "\n".join(f"{f['id']}: {f['statement']}\n出处: {corpus['source_urls'][f['source']]}#{f['anchor']}" for f in facts)
            call_id = f"fixed_{turn}_{group}"
            history.extend([
                AIMessage(content="", tool_calls=[{"name": "fixed_evidence", "args": {"group": group}, "id": call_id}]),
                ToolMessage(content=content, name="fixed_evidence", tool_call_id=call_id,
                            artifact={"sources": [{"url": u} for u in urls], "fact_ids": [f["id"] for f in facts]}),
            ])
    return history


def input_profile(messages):
    """记录角色、字节和精确重复正文；这些是输入结构指标，不冒充 Token 估算。

    实际 Token 来自模型 usage，包含模型模板/工具 Schema 等提供方开销，不能用
    文本字符或重复字节直接换算。这里只记录计数/摘要，不保存提示词和工具正文。
    """
    roles = Counter()
    seen = set()
    content_bytes = tool_bytes = repeated_bytes = 0
    for message in messages:
        roles[message.type] += 1
        content = message.content if isinstance(message.content, str) else json.dumps(message.content, ensure_ascii=False)
        size = len(content.encode("utf-8"))
        content_bytes += size
        if isinstance(message, ToolMessage):
            digest = hashlib.sha256(content.encode()).hexdigest()
            tool_bytes += size
            if digest in seen:
                repeated_bytes += size
            seen.add(digest)
    return {"messages": len(messages), "roles": dict(roles), "content_utf8_bytes": content_bytes,
            "tool_content_utf8_bytes": tool_bytes, "repeated_tool_utf8_bytes": repeated_bytes,
            "repeated_tool_byte_fraction": repeated_bytes / tool_bytes if tool_bytes else 0}


class InputEvidence(AsyncCallbackHandler):
    """从实际模型调用采集输入规模、实际用量和耗时，不记录正文或内部推理。"""

    def __init__(self):
        self.pending = {}
        self.calls = []

    async def on_chat_model_start(self, serialized, messages, *, run_id, metadata=None, **kwargs):
        """每个模型请求独立归属节点；当前夹具是单请求，无批量消息混合。"""
        self.pending[run_id] = {"node": (metadata or {}).get("langgraph_node"),
                                "input_profile": input_profile([m for batch in messages for m in batch]),
                                "started": perf_counter()}

    async def on_llm_end(self, response, *, run_id, **kwargs):
        """用提供方实际 usage 记账，缺失时明确记空，不能补成零后当完整数据。"""
        record = self.pending.pop(run_id)
        elapsed = round(perf_counter() - record.pop("started"), 3)
        for batch in response.generations:
            for generation in batch:
                message = generation.message
                self.calls.append({**record, "elapsed_seconds": elapsed,
                                   "finish_reason": message.response_metadata.get("finish_reason"),
                                   "usage": message.usage_metadata, "error_type": None})

    async def on_llm_error(self, error, *, run_id, **kwargs):
        """失败也保留请求规模；只记录类型，不把服务端凭据错误原文落盘。"""
        record = self.pending.pop(run_id, {"started": perf_counter()})
        elapsed = round(perf_counter() - record.pop("started"), 3)
        self.calls.append({**record, "elapsed_seconds": elapsed, "finish_reason": None,
                           "usage": None, "error_type": type(error).__name__})


@tool
def fixed_evidence(group: int) -> str:
    """Read one group of fixed official-document evidence."""
    # 只给真实 Researcher 提供匹配历史的 Schema；实验中不会执行新生成的工具调用。
    raise RuntimeError("Decision probe must not execute tools")


async def run_trial(corpus, variant, repeat, destination, timeout=120):
    """调用三个真实节点并记录失败；模型决定不改变固定的工具历史或调用轨迹。"""
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    history = build_history(corpus, VARIANTS[variant])
    sources = source_urls_from_messages(history)
    observer = InputEvidence()
    previous_loader = workflow.get_all_tools
    report, compressed, error = "", {}, None

    async def fixed_tools(_):
        """限定探针可见 Schema，避免发现远端服务；原加载函数在 finally 恢复。"""
        return [fixed_evidence, tool(ResearchComplete)]

    async def invoke(node, state):
        """通过 RunnableLambda 传递真实回调上下文，节点内部模型调用自动继承。"""
        return await RunnableLambda(node).ainvoke(state, {
            "configurable": CONFIG, "callbacks": [observer], "metadata": {"langgraph_node": node.__name__},
        })

    async def chain():
        nonlocal compressed, report
        # 探针只测 Researcher 请求，输出决策不追加历史、不执行工具，确保两组材料相同。
        await invoke(workflow.researcher, {"researcher_messages": history, "research_topic": corpus["task"]})
        compressed = await invoke(workflow.compress_research, {"researcher_messages": history})
        result = await invoke(workflow.final_report_generation, {
            "messages": [HumanMessage(content=corpus["task"])], "research_brief": corpus["task"],
            "notes": [compressed["compressed_research"]], "source_urls": compressed["source_urls"],
        })
        report = str(result["final_report"])

    started = perf_counter()
    try:
        workflow.get_all_tools = fixed_tools
        await asyncio.wait_for(chain(), timeout)
    except Exception as exc:
        error = type(exc).__name__
    finally:
        workflow.get_all_tools = previous_loader
    checked = report_source_check(report, sources, CONFIG["source_allowed_domains"], 2)
    calls = observer.calls
    error_calls = [c for c in calls if c.get("error_type")]
    passed = bool(report) and error is None and not error_calls and checked.passed
    row = {"variant": variant, "repeat": repeat, "engineering_passed": passed,
           "error_type": error, "elapsed_seconds": round(perf_counter() - started, 3),
           "history_profile": input_profile(history), "source_urls": sources,
           "fact_ids": sorted({fid for m in history if isinstance(m, ToolMessage) for fid in m.artifact["fact_ids"]}),
           "source_check": {"passed": checked.passed, "error_codes": checked.error_codes},
           "compression_attempts": compressed.get("compression_attempts"),
           "model_calls": calls, "usage_missing": sum(c.get("usage") is None for c in calls),
           "semantic_review": "pending_manual_review", "report_sha256": hashlib.sha256(report.encode()).hexdigest()}
    (destination / "evidence.json").write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding="utf-8")
    (destination / "report.md").write_text(report, encoding="utf-8")
    (destination / "compressed.md").write_text(compressed.get("compressed_research", ""), encoding="utf-8")
    return row


def production_hashes():
    """实验只新增脚本/夹具；用生产源码摘要证明没有暗中修改工作流。"""
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((ROOT / "src/open_deep_research").rglob("*.py"))}


async def experiment(args):
    """预先冻结材料和评分标准，交替顺序；新目录保护此前证据。"""
    output = Path(args.output)
    if output.exists() and any(output.iterdir()):
        raise FileExistsError("Choose an empty output directory; previous evidence is preserved")
    output.mkdir(parents=True, exist_ok=True)
    load_dotenv(ROOT / ".env", override=True)
    # 环境变量在本项目配置中优先，显式统一本次进程，不改用户 .env。
    for name, value in CONFIG.items():
        os.environ[name.upper()] = json.dumps(value) if isinstance(value, (list, bool)) else str(value)
    os.environ["LANGSMITH_TRACING"] = "false"
    corpus = load_corpus(args.corpus)
    hashes = production_hashes()
    settings = Configuration.from_runnable_config()
    metadata = {"dataset_id": corpus["dataset_id"], "corpus_sha256": hashlib.sha256(Path(args.corpus).read_bytes()).hexdigest(),
                "production_hashes_before": hashes, "config": CONFIG, "variants": VARIANTS,
                "models": {name: getattr(settings, name) for name in ["research_model", "compression_model", "final_report_model"]},
                "python": platform.python_version(), "repeats": args.repeats,
                "dependencies": {p: importlib.metadata.version(p) for p in ["langchain-core", "langgraph", "langchain-deepseek"]},
                "scope": "fixed-history node experiment; researcher decision probe, compression, report; no live search or supervisor",
                "limitations": ["single topic", "synthetic repeated history", "LLM/cache variable", "manual semantic review separately required", "no Context Manager treatment"]}
    (output / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.copyfile(args.corpus, output / "corpus.json")
    shutil.copyfile(__file__, output / "benchmark_context_baseline.py")
    rows = []
    for repeat in range(args.repeats):
        order = ["compact", "repeated"] if repeat % 2 == 0 else ["repeated", "compact"]
        for variant in order:
            print(f"START repeat={repeat} variant={variant}", flush=True)
            row = await run_trial(corpus, variant, repeat, output / str(repeat) / variant, args.timeout)
            rows.append(row)
            with (output / "raw.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(json.dumps({k: row[k] for k in ["variant", "repeat", "engineering_passed", "error_type", "elapsed_seconds", "usage_missing"]}), flush=True)
    result = {"production_unchanged": hashes == production_hashes(), "trials": len(rows),
              "engineering_passes": sum(row["engineering_passed"] for row in rows),
              "semantic_review": "pending_manual_review"}
    (output / "completion.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result), flush=True)
    if not result["production_unchanged"]:
        raise ValueError("Production changed during baseline experiment")


def main():
    """真实模型必须 --live；默认4次条件运行，每次至少3次模型调用。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--corpus", type=Path, default=CORPUS)
    parser.add_argument("--output", default="logs/context-baseline/fixed")
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()
    if not args.live or args.repeats < 1:
        parser.error("Use --live with positive repeats; model usage is billed")
    asyncio.run(experiment(args))


if __name__ == "__main__":
    main()
