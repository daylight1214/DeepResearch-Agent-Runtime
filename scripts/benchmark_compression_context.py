"""压缩上下文前后实验：冻结旧节点，分离输出检查、只读投影与精确去重。

重复历史上比较5组，各2次；短历史另做旧/新配对2次，总14次条件运行。
只调用压缩和报告，不搜索、不重新运行Researcher决策探针；保留全部失败。
"""

import argparse
import ast
import asyncio
import hashlib
import importlib.util
import json
import os
import shutil
import sys
from copy import deepcopy
from pathlib import Path
from time import perf_counter

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableLambda

from open_deep_research import deep_researcher as workflow
from open_deep_research.runtime.context.strategies import _is_tool_protocol_output, _response_text
from open_deep_research.runtime.context import CompressionContext, prepare_compression_context
from open_deep_research.source_policy import report_source_check, source_urls_from_messages

if __package__:
    from .benchmark_context_baseline import CONFIG, CORPUS, InputEvidence, build_history, load_corpus, production_hashes
else:
    from benchmark_context_baseline import CONFIG, CORPUS, InputEvidence, build_history, load_corpus, production_hashes


ARMS = ["legacy", "guard_only", "dedup_only", "projection_only", "current"]
SNAPSHOT = Path("logs/context-refinement/baseline_source")


def dedup_fixture_history(messages):
    """仅用于消融组：删除固定夹具中完整的重复AI/tool对，不用于生产多工具历史。

    明确限制一请求一结果的夹具结构；不把简单删除ToolMessage的错误实现当作去重对照。
    """
    copied = deepcopy(list(messages))
    if not copied or not isinstance(copied[0], HumanMessage) or (len(copied) - 1) % 2:
        raise ValueError("Expected the preregistered one-call/one-result fixture")
    result, seen = [copied[0]], set()
    for i in range(1, len(copied), 2):
        request, response = copied[i:i + 2]
        if (not isinstance(request, AIMessage) or len(request.tool_calls) != 1
                or not isinstance(response, ToolMessage) or request.tool_calls[0]["id"] != response.tool_call_id):
            raise ValueError("Expected paired fixed evidence calls")
        key = json.dumps({"name": response.name, "content": response.content, "artifact": response.artifact,
                          "status": response.status}, ensure_ascii=False, sort_keys=True)
        if key not in seen:
            seen.add(key)
            result.extend([request, response])
    return result


def load_frozen_node(snapshot=SNAPSHOT):
    """校验快照，独立加载旧压缩辅助模块及旧节点，不覆盖当前模块或切换工作区。"""
    snapshot = Path(snapshot)
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    for path, digest in manifest["files"].items():
        if hashlib.sha256((snapshot / path).read_bytes()).hexdigest() != digest:
            raise ValueError("Frozen baseline hash mismatch")
    name = "_compression_context_frozen_helper"
    spec = importlib.util.spec_from_file_location(name, snapshot / "src/open_deep_research/compression.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    source = (snapshot / "src/open_deep_research/deep_researcher.py").read_text(encoding="utf-8")
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.AsyncFunctionDef) and n.name == "compress_research")
    namespace = dict(vars(workflow))
    namespace["compress_with_budget"] = module.compress_with_budget
    exec(compile(ast.Module(body=[node], type_ignores=[]), "<pre-context-compression-node>", "exec"), namespace)
    return namespace["compress_research"], manifest


def make_node(arm, legacy):
    """4个新组复用同一个生产节点AST和同一输出检查，只替换输入准备函数。"""
    if arm == "legacy":
        return legacy
    if arm == "current":
        return workflow.compress_research
    if arm not in ARMS:
        raise ValueError("Unknown experiment arm")

    def prepare(messages, *, research_topic="", **kwargs):
        if arm == "projection_only":
            return prepare_compression_context(messages, research_topic=research_topic, deduplicate=False)
        original = list(messages)
        selected = dedup_fixture_history(original) if arm == "dedup_only" else deepcopy(original)
        count = sum(isinstance(m, ToolMessage) for m in original)
        kept = sum(isinstance(m, ToolMessage) for m in selected)
        return CompressionContext(tuple(selected), len(original), count, kept, count - kept, False)

    source = Path(workflow.__file__).read_text(encoding="utf-8")
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.AsyncFunctionDef) and n.name == "compress_research")
    namespace = dict(vars(workflow))
    namespace["prepare_compression_context"] = prepare
    exec(compile(ast.Module(body=[node], type_ignores=[]), f"<context-arm-{arm}>", "exec"), namespace)
    return namespace["compress_research"]


class OutputEvidence(InputEvidence):
    """在已有真实回调中额外标记原始输出形态，不存模型正文或自评分。"""

    async def on_llm_end(self, response, *, run_id, **kwargs):
        start = len(self.calls)
        await super().on_llm_end(response, run_id=run_id, **kwargs)
        generations = [g for batch in response.generations for g in batch]
        for item, generation in zip(self.calls[start:], generations):
            item["output_is_tool_protocol"] = _is_tool_protocol_output(generation.message, _response_text(generation.message))


async def trial(corpus, arm, shape, repeat, node, destination, timeout):
    """固定资料执行压缩→报告；错误和被拒绝的协议尝试均计入，不隐去失败。"""
    destination.mkdir(parents=True, exist_ok=False)
    history = build_history(corpus, 4 if shape == "repeated" else 1)
    observer = OutputEvidence()
    compressed, report, error, reason = {}, "", None, None

    async def invoke(function, state, stage):
        return await RunnableLambda(function).ainvoke(state, {
            "configurable": CONFIG, "callbacks": [observer], "metadata": {"langgraph_node": stage},
        })

    async def chain():
        nonlocal compressed, report
        compressed = await invoke(node, {"researcher_messages": history, "research_topic": corpus["task"]}, "compress_research")
        result = await invoke(workflow.final_report_generation, {
            "messages": [HumanMessage(content=corpus["task"])], "research_brief": corpus["task"],
            "notes": [compressed["compressed_research"]], "source_urls": compressed["source_urls"],
        }, "final_report_generation")
        report = str(result["final_report"])

    started = perf_counter()
    try:
        await asyncio.wait_for(chain(), timeout)
    except Exception as exc:
        error, reason = type(exc).__name__, getattr(exc, "reason", None)
    calls = observer.calls
    checked = report_source_check(report, source_urls_from_messages(history), ["docs.python.org"], 2)
    notes = compressed.get("compressed_research", "")
    body = notes.split("\n\n### 原始来源 URL（工具提供）", 1)[0]
    note_protocol = bool(notes) and _is_tool_protocol_output(AIMessage(content=body), body)
    # legacy原工程契约仍单独记录；新增协议检查不能回填成历史版本已有能力。
    original_gate = bool(report) and error is None and checked.passed
    result = {"arm": arm, "shape": shape, "repeat": repeat, "error_type": error, "failure_reason": reason,
              "elapsed_seconds": round(perf_counter() - started, 3),
              "original_engineering_gate": original_gate,
              "notes_are_tool_protocol": note_protocol,
              "strict_engineering_gate": original_gate and not note_protocol,
              "source_check": {"passed": checked.passed, "error_codes": checked.error_codes},
              "compression_attempts": compressed.get("compression_attempts"),
              "compression_context": compressed.get("compression_context"),
              "model_calls": calls, "usage_missing": sum(c.get("usage") is None for c in calls),
              "report_sha256": hashlib.sha256(report.encode()).hexdigest(),
              "compressed_sha256": hashlib.sha256(notes.encode()).hexdigest(),
              "semantic_review": "pending_review"}
    (destination / "evidence.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (destination / "report.md").write_text(report, encoding="utf-8")
    (destination / "compressed.md").write_text(notes, encoding="utf-8")
    return result


async def experiment(args):
    """预先冻结材料、组别、顺序与源码，运行期间不调参、不改处理组。"""
    output = Path(args.output)
    if output.exists() and any(output.iterdir()):
        raise FileExistsError("Choose an empty output directory; previous evidence is preserved")
    legacy, manifest = load_frozen_node(args.snapshot)
    nodes = {arm: make_node(arm, legacy) for arm in ARMS}
    load_dotenv(".env", override=True)
    for key, value in CONFIG.items():
        os.environ[key.upper()] = json.dumps(value) if isinstance(value, (list, bool)) else str(value)
    os.environ["LANGSMITH_TRACING"] = "false"
    corpus = load_corpus(args.corpus)
    hashes = production_hashes()
    output.mkdir(parents=True, exist_ok=True)
    from open_deep_research.configuration import Configuration
    settings = Configuration.from_runnable_config()
    metadata = {"design": "frozen legacy; shared new output guard in 2x2 dedup/projection ablation; short-history legacy/current regression",
                "arms": ARMS, "repeats": args.repeats, "config": CONFIG, "baseline_manifest": manifest,
                "production_hashes": hashes, "corpus_sha256": hashlib.sha256(Path(args.corpus).read_bytes()).hexdigest(),
                "models": {k: getattr(settings, k) for k in ["compression_model", "final_report_model"]},
                "scope": "fixed compression/report nodes; no researcher, supervisor or live search",
                "limits": ["single topic", "LLM/cache not frozen", "manual/assistant review separate", "not full Context Manager or total research cost evaluation"]}
    (output / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.copyfile(args.corpus, output / "corpus.json")
    harness = output / "harness"
    harness.mkdir()
    for name in ["benchmark_compression_context.py", "benchmark_context_baseline.py"]:
        shutil.copyfile(Path(__file__).with_name(name), harness / name)
    rows = []
    for repeat in range(args.repeats):
        order = ARMS if repeat % 2 == 0 else list(reversed(ARMS))
        short = ["legacy", "current"] if repeat % 2 == 0 else ["current", "legacy"]
        for shape, arms in [("repeated", order), ("compact", short)]:
            for arm in arms:
                print(f"START {shape} repeat={repeat} arm={arm}", flush=True)
                result = await trial(corpus, arm, shape, repeat, nodes[arm], output / shape / str(repeat) / arm, args.timeout)
                rows.append(result)
                with (output / "raw.jsonl").open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(result, ensure_ascii=False) + "\n")
                print(json.dumps({k: result[k] for k in ["shape", "arm", "repeat", "strict_engineering_gate", "notes_are_tool_protocol", "error_type", "compression_attempts"]}), flush=True)
    completion = {"trials": len(rows), "source_unchanged_during_experiment": production_hashes() == hashes,
                  "usage_missing": sum(row["usage_missing"] for row in rows), "semantic_review": "pending_review"}
    (output / "completion.json").write_text(json.dumps(completion, indent=2), encoding="utf-8")
    print(json.dumps(completion), flush=True)
    if not completion["source_unchanged_during_experiment"]:
        raise ValueError("Source changed during experiment; preserve results without interpreting treatment")


def main():
    """显式允许付费模型；14次条件运行的报告重写和协议纠正都计入。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--snapshot", type=Path, default=SNAPSHOT)
    parser.add_argument("--corpus", type=Path, default=CORPUS)
    parser.add_argument("--output", default="logs/context-refinement/paired")
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()
    if not args.live or args.repeats < 1:
        parser.error("Use --live with positive repeats; model usage is billed")
    asyncio.run(experiment(args))


if __name__ == "__main__":
    main()
