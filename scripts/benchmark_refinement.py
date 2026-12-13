"""比较本轮前的工作区快照和当前实现；真实联网、小样本、保留所有失败。"""

import argparse
import ast
import asyncio
import contextlib
import hashlib
import importlib.util
import json
import platform
import shutil
import statistics
import sys
import types
from pathlib import Path

from open_deep_research import deep_researcher as workflow

if __package__:
    from .run_baseline import run
    from .benchmark_research import TOPICS
else:
    from run_baseline import run
    from benchmark_research import TOPICS


def load_baseline(snapshot: Path):
    """校验快照 hash，独立加载旧工具和整张旧图，防止只切标签未切逻辑。

    旧图只将 utils import 指向独立旧模块；依赖版本、结构化兼容修复和模型
    选项共享。Configuration/State 的新增兼容字段不会被旧函数读取。
    Runtime 精简属于等价删除，仍共享其已通过回归的核心实现。
    """
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    for relative, digest in manifest["files"].items():
        if hashlib.sha256((snapshot / relative).read_bytes()).hexdigest() != digest:
            raise ValueError("Baseline snapshot hash mismatch")
    # 提示词等共享部分必须保持原样，否则无法分离本轮改造效果。
    for relative in ["src/open_deep_research/prompts.py", "src/open_deep_research/model_options.py",
                     "src/open_deep_research/structured_output.py"]:
        if hashlib.sha256(Path(relative).read_bytes()).hexdigest() != manifest["files"][relative]:
            raise ValueError("Shared model compatibility or prompts changed")
    module_name = "_refinement_baseline_utils"
    spec = importlib.util.spec_from_file_location(module_name, snapshot / "src/open_deep_research/utils.py")
    old_utils = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = old_utils
    spec.loader.exec_module(old_utils)
    tree = ast.parse((snapshot / "src/open_deep_research/deep_researcher.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "open_deep_research.utils":
            node.module = module_name
    old_workflow = types.ModuleType("_refinement_baseline_workflow")
    sys.modules[old_workflow.__name__] = old_workflow
    exec(compile(tree, "<frozen-pre-refinement-workflow>", "exec"), vars(old_workflow))
    return old_workflow, old_utils, manifest


def current_hashes():
    """记录生产代码与实验器，保证实验期间没有边看结果边改处理组。"""
    files = sorted(Path("src/open_deep_research").rglob("*.py"))
    files += [Path(__file__), Path(__file__).with_name("run_baseline.py")]
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


async def experiment(args):
    """固定起始预算及 AB/BA 顺序；新增重试的实际消耗计入结果。"""
    output = Path(args.output)
    if output.exists() and any(output.iterdir()):
        raise FileExistsError("Choose an empty output directory; old evidence is preserved")
    old, _, baseline_manifest = load_baseline(Path(args.snapshot))
    output.mkdir(parents=True, exist_ok=True)
    harness = output / "harness"
    harness.mkdir()
    for name in ["benchmark_refinement.py", "run_baseline.py", "benchmark_research.py"]:
        shutil.copyfile(Path(__file__).with_name(name), harness / name)
    hashes = current_hashes()
    common = {
        "MCP_SERVERS": "[]", "DEEPSEEK_THINKING_ENABLED": "false",
        "MAX_CONTENT_LENGTH": "3000", "SUMMARIZATION_MODEL_MAX_TOKENS": "1536",
        "COMPRESSION_MODEL_MAX_TOKENS": "3072", "COMPRESSION_MAX_OUTPUT_TOKENS": "8192",
        "COMPRESSION_MAX_ATTEMPTS": "3", "FINAL_REPORT_MODEL_MAX_TOKENS": "1536",
        "SOURCE_MIN_CITATIONS": "2", "REPORT_MAX_CJK_CHARS": "500", "REPORT_MAX_REVISIONS": "2",
    }
    domains = {"mcp_tools": ["modelcontextprotocol.io"], "asyncio_cancel": ["docs.python.org"]}
    metadata = {"baseline_manifest": baseline_manifest, "current_source_hashes": hashes,
                "python": platform.python_version(), "topics": TOPICS, "domains": domains,
                "common_limits_override": common, "repeats": args.repeats,
                "design": "pre-refinement working tree vs current; independent old utils/full graph; AB/BA",
                "limitations": ["small sample", "live search/LLM/cache uncontrolled", "shared current dependencies and compatible state/config", "URL/length checks do not establish semantic correctness", "adaptive retry may consume extra tokens"]}
    (output / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    current = workflow.deep_researcher
    rows = []
    try:
        for topic_id, topic in TOPICS.items():
            for repeat in range(args.repeats):
                order = ["baseline", "current"] if repeat % 2 == 0 else ["current", "baseline"]
                for variant in order:
                    destination = output / topic_id / str(repeat) / variant
                    destination.mkdir(parents=True)
                    workflow.deep_researcher = old.deep_researcher if variant == "baseline" else current
                    limits = {**common, "SOURCE_ALLOWED_DOMAINS": json.dumps(domains[topic_id])}
                    print(f"START {topic_id} {repeat} {variant}", flush=True)
                    with (destination / "trace.log").open("w", encoding="utf-8") as trace, contextlib.redirect_stdout(trace):
                        passed = await run(destination, args.timeout, topic=topic, limits_override=limits)
                    evidence = json.loads((destination / "evidence.json").read_text(encoding="utf-8"))
                    calls = evidence["model_calls"]
                    compression = [c for c in calls if c.get("node") == "compress_research"]
                    row = {"topic_id": topic_id, "repeat": repeat, "variant": variant, "passed": passed,
                           "elapsed_seconds": evidence["elapsed_seconds"], "error_type": evidence["error_type"],
                           "report_generated": evidence["checks"]["nonempty_report"],
                           "source_policy_passed": evidence["source_policy"]["passed"],
                           "valid_official_citations": len(evidence["source_policy"]["valid_cited_urls"]),
                           "report_cjk_chars": evidence["report_cjk_chars"],
                           "accepted_compression_complete": evidence["checks"]["accepted_compression_complete"],
                           "raw_compression_length_calls": sum(c["finish_reason"] == "length" for c in compression),
                           "compression_steps": evidence["compression_steps"],
                           "input_tokens": sum((c.get("usage") or {}).get("input_tokens", 0) for c in calls),
                           "output_tokens": sum((c.get("usage") or {}).get("output_tokens", 0) for c in calls),
                           "usage_missing": sum(c.get("usage") is None for c in calls),
                           "search_calls": sum(t["name"] == "tavily_search" for t in evidence["tools"]),
                           "evidence": str(destination / "evidence.json")}
                    rows.append(row)
                    with (output / "raw.jsonl").open("a", encoding="utf-8") as handle:
                        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                    print("RESULT", json.dumps(row, ensure_ascii=False), flush=True)
    finally:
        workflow.deep_researcher = current
    if hashes != current_hashes():
        raise ValueError("Source changed during the experiment; do not interpret the results")
    summary = {}
    for variant in ["baseline", "current"]:
        selected = [r for r in rows if r["variant"] == variant]
        summary[variant] = {"runs": len(selected), "strict_passes": sum(r["passed"] for r in selected),
                            "generated": sum(r["report_generated"] for r in selected),
                            "source_passes": sum(r["source_policy_passed"] for r in selected),
                            "length_passes": sum(r["report_generated"] and r["report_cjk_chars"] <= 500 for r in selected),
                            "compression_complete_runs": sum(r["accepted_compression_complete"] for r in selected),
                            "raw_compression_length_calls": sum(r["raw_compression_length_calls"] for r in selected),
                            "median_seconds_all_runs": statistics.median(r["elapsed_seconds"] for r in selected),
                            "input_tokens": sum(r["input_tokens"] for r in selected),
                            "output_tokens": sum(r["output_tokens"] for r in selected),
                            "usage_missing": sum(r["usage_missing"] for r in selected)}
    (output / "summary.json").write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SUMMARY", json.dumps(summary, ensure_ascii=False), flush=True)


def main():
    """显式付费运行、独立新目录；默认沿用此前两个任务各两次配对。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--snapshot", default="logs/refinement/baseline_source")
    parser.add_argument("--output", default="logs/refinement/paired")
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=180)
    args = parser.parse_args()
    if not args.live or args.repeats < 1:
        parser.error("Use --live with positive repeats; model/search usage is billed")
    asyncio.run(experiment(args))


if __name__ == "__main__":
    main()
