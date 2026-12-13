"""真实研究的配对消融实验：只切换工具调度层，其余兼容修复及预算共享。"""

import argparse
import ast
import asyncio
import contextlib
import hashlib
import io
import json
import platform
import statistics
import subprocess
from pathlib import Path

from langgraph.graph import START, END, StateGraph

from open_deep_research import deep_researcher as workflow
from open_deep_research.configuration import Configuration
from open_deep_research.state import ResearcherState, ResearcherOutputState

# 直接运行脚本时 scripts 已在 sys.path，避免依赖 tests 包或安装脚本目录。
if __package__:
    from .run_baseline import run
else:
    from run_baseline import run


TOPICS = {
    "mcp_tools": "请用不超过500个汉字的中文解释MCP tools/list与tools/call流程。依据官方文档，实际搜索并引用至少两个不同的真实来源。仅分派一个Researcher，每次只搜一个查询，不做无关扩展。",
    "asyncio_cancel": "请用不超过500个汉字的中文比较Python 3.11 asyncio.wait_for与asyncio.timeout的超时和取消行为。依据Python官方文档，实际搜索并引用至少两个不同来源。仅分派一个Researcher，每次只搜一个查询。",
}


def baseline_graph(ref):
    """从 Git 提取旧调度函数，重建子图；不回退共享的模型接入与预算修复。"""
    source = subprocess.check_output(
        ["git", "show", f"{ref}:src/open_deep_research/deep_researcher.py"], text=True, encoding="utf-8",
    )
    nodes = [n for n in ast.parse(source).body if isinstance(n, ast.AsyncFunctionDef)
             and n.name in {"execute_tool_safely", "researcher_tools"}]
    if len(nodes) != 2 or any("ToolRuntime" in ast.unparse(n) for n in nodes):
        raise ValueError("Baseline must precede Tool Runtime development")
    namespace = dict(vars(workflow))
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "<git-dispatch-baseline>", "exec"), namespace)
    builder = StateGraph(ResearcherState, output_schema=ResearcherOutputState, config_schema=Configuration)
    builder.add_node("researcher", workflow.researcher)
    builder.add_node("researcher_tools", namespace["researcher_tools"])
    builder.add_node("compress_research", workflow.compress_research)
    builder.add_edge(START, "researcher")
    builder.add_edge("compress_research", END)
    return builder.compile(), hashlib.sha256(source.encode()).hexdigest()


async def experiment(args):
    """交替 AB/BA 顺序并保留每次失败；小样本不用于宣称普遍速度或质量提升。"""
    commit = subprocess.check_output(["git", "rev-parse", args.baseline_ref], text=True).strip()
    old_graph, old_hash = baseline_graph(commit)
    current_graph = workflow.researcher_subgraph
    folder = Path(args.output)
    folder.mkdir(parents=True, exist_ok=True)
    paths = [Path("src/open_deep_research/deep_researcher.py"), Path("src/open_deep_research/utils.py"),
             Path("src/open_deep_research/configuration.py"), Path("src/open_deep_research/model_options.py")]
    paths += sorted(Path("src/open_deep_research/runtime").rglob("*.py"))
    hashes = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    # 同一套非思考模式、结构化修复、搜索与输出预算用于两组；不执行 MCP。
    limits = {"MCP_SERVERS": "[]", "DEEPSEEK_THINKING_ENABLED": "false",
              "MAX_CONTENT_LENGTH": "3000", "SUMMARIZATION_MODEL_MAX_TOKENS": "1536",
              "COMPRESSION_MODEL_MAX_TOKENS": "3072", "FINAL_REPORT_MODEL_MAX_TOKENS": "1536"}
    rows = []
    raw = folder / "raw.jsonl"
    if raw.exists():
        raise FileExistsError("Choose a fresh output directory; existing experiment data is preserved")
    try:
        for topic_id, topic in TOPICS.items():
            for repeat in range(args.repeats):
                order = ["baseline", "current"] if repeat % 2 == 0 else ["current", "baseline"]
                for variant in order:
                    destination = folder / topic_id / str(repeat) / variant
                    destination.mkdir(parents=True, exist_ok=True)
                    workflow.researcher_subgraph = old_graph if variant == "baseline" else current_graph
                    print(f"START {topic_id} repeat={repeat} variant={variant}", flush=True)
                    # 模型结束摘要写入单次 trace，终端每次仅显示开始/结论；不保存提示词或密钥。
                    with (destination / "trace.log").open("w", encoding="utf-8") as trace, contextlib.redirect_stdout(trace):
                        passed = await run(destination, args.timeout, topic=topic, limits_override=limits)
                    evidence = json.loads((destination / "evidence.json").read_text(encoding="utf-8"))
                    calls = evidence["model_calls"]
                    row = {"topic_id": topic_id, "repeat": repeat, "variant": variant, "passed": passed,
                           "elapsed_seconds": evidence["elapsed_seconds"], "error_type": evidence["error_type"],
                           "input_tokens": sum((c.get("usage") or {}).get("input_tokens", 0) for c in calls),
                           "output_tokens": sum((c.get("usage") or {}).get("output_tokens", 0) for c in calls),
                           "search_calls": sum(t["name"] == "tavily_search" for t in evidence["tools"]),
                           "sources": len(evidence["search_sources"]), "cited_sources": len(evidence["cited_search_sources"]),
                           "models": evidence["models"], "thinking_enabled": evidence["deepseek_thinking_enabled"],
                           "evidence": str(destination / "evidence.json")}
                    rows.append(row)
                    with raw.open("a", encoding="utf-8") as handle:
                        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                    print("RESULT", json.dumps(row, ensure_ascii=False), flush=True)
    finally:
        workflow.researcher_subgraph = current_graph
    summary = {}
    for variant in ["baseline", "current"]:
        selected = [r for r in rows if r["variant"] == variant]
        successful = [r for r in selected if r["passed"]]
        summary[variant] = {"runs": len(selected), "successful_runs": len(successful),
                            "success_rate": len(successful) / len(selected),
                            "successful_latency_median_seconds": statistics.median([r["elapsed_seconds"] for r in successful]) if successful else None,
                            "total_input_tokens": sum(r["input_tokens"] for r in selected),
                            "total_output_tokens": sum(r["output_tokens"] for r in selected)}
    report = {"baseline_commit": commit, "baseline_file_sha256": old_hash, "python": platform.python_version(),
              "design": "shared compatibility and budgets; original dispatcher ablation; AB/BA",
              "repeats_per_topic": args.repeats, "topics": TOPICS, "limits_override": limits,
              "source_hashes": hashes, "summary": summary, "rows": rows,
              "limitations": ["small sample", "live search and LLM outputs vary", "provider caches uncontrolled", "not a pristine historical installation", "mechanical citation check is not semantic quality scoring"]}
    (folder / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SUMMARY", json.dumps(summary, ensure_ascii=False), flush=True)


def main():
    """真实实验必须显式 --live；不覆盖旧结果，不隐去失败样本。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--baseline-ref", default="be9e0f3")
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=150)
    parser.add_argument("--output", default="logs/experiments/research")
    args = parser.parse_args()
    if not args.live or args.repeats < 1:
        parser.error("Use --live with positive repeats; model/search usage is billed")
    asyncio.run(experiment(args))


if __name__ == "__main__":
    main()
