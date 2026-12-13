"""只分析已保存的配对研究证据，不再次调用模型或搜索，不覆盖原始结果。"""

import argparse
import hashlib
import json
import statistics
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit


def official_document(url, topic):
    """按任务原文检查官方文档来源；GitHub issue 不等于规范文档。"""
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if topic == "mcp_tools":
        return (host == "modelcontextprotocol.io" or host.endswith(".modelcontextprotocol.io")
                or host in {"github.com", "raw.githubusercontent.com"}
                and parsed.path.startswith("/modelcontextprotocol/")
                and "/issues/" not in parsed.path and "/pull/" not in parsed.path)
    return host == "docs.python.org" and parsed.path.startswith("/3.11/")


def analyze(folder):
    """保留原机械判据，另审计原任务要求，禁止挑选成功样本来比较耗时。"""
    original = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    raw = [json.loads(line) for line in (folder / "raw.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(raw) == 8 and len({(r["topic_id"], r["repeat"], r["variant"]) for r in raw}) == 8
    rows = []
    for record in raw:
        evidence_path = Path(record["evidence"])
        data = json.loads(evidence_path.read_text(encoding="utf-8"))
        checks, calls = data["checks"], data["model_calls"]
        # 字数不合规不等于节点崩溃；分开报告链路完成和任务验收。
        flow = all(checks[name] for name in [
            "required_nodes", "successful_search_with_sources", "nonempty_report",
            "report_not_failure_message", "no_execution_error", "no_tool_errors",
        ])
        official_count = sum(official_document(u, record["topic_id"]) for u in data["cited_search_sources"])
        missing = sum(not call.get("usage") for call in calls)
        # 已观测 Token 可以求和；若元数据缺失，不把它写成完整总量或零费用。
        observed = {name: sum((call.get("usage") or {}).get(name, 0) for call in calls)
                    for name in ["input_tokens", "output_tokens"]}
        index, compression_length = -1, 0
        trace = evidence_path.with_name("trace.log").read_text(encoding="utf-8")
        for line in trace.splitlines():
            if line.startswith("MODEL_END:"):
                index += 1
            elif line.strip() == "NODE: compress_research" and index >= 0:
                compression_length += calls[index]["finish_reason"] == "length"
        assert index + 1 == len(calls), "Trace and usage observations disagree"
        rows.append({**record, "flow_completed": flow, "mechanical_acceptance": data["passed"],
                     "failed_checks": [key for key, value in checks.items() if not value],
                     "report_cjk_chars": data["report_cjk_chars"], "official_cited_documents": official_count,
                     "task_requirements_met": data["passed"] and data["report_cjk_chars"] <= 500 and official_count >= 2,
                     "missing_usage_calls": missing, "model_calls": len(calls),
                     "observed_tokens": observed,
                     "cache_read_tokens": sum((c.get("usage") or {}).get("input_token_details", {}).get("cache_read", 0) for c in calls),
                     "compression_truncated_calls": compression_length,
                     "final_truncated": calls[-1]["finish_reason"] == "length",
                     "settings": {"limits": data["limits"], "models": data["models"],
                                  "thinking": data["deepseek_thinking_enabled"]}})
    assert len({json.dumps(r["settings"], sort_keys=True) for r in rows}) == 1, "Settings differ across variants"
    pairs = []
    for topic in original["topics"]:
        for repeat in range(original["repeats_per_topic"]):
            pair = {r["variant"]: r for r in rows if r["topic_id"] == topic and r["repeat"] == repeat}
            assert set(pair) == {"baseline", "current"}
            pairs.append({"topic": topic, "repeat": repeat,
                          "baseline_seconds": pair["baseline"]["elapsed_seconds"],
                          "current_seconds": pair["current"]["elapsed_seconds"],
                          "delta_seconds": round(pair["current"]["elapsed_seconds"] - pair["baseline"]["elapsed_seconds"], 3)})
    groups = {}
    for variant in ["baseline", "current"]:
        group = [r for r in rows if r["variant"] == variant]
        times = [r["elapsed_seconds"] for r in group]
        missing = sum(r["missing_usage_calls"] for r in group)
        groups[variant] = {
            "n": len(group), "flow_completed": sum(r["flow_completed"] for r in group),
            "mechanical_passed": sum(r["mechanical_acceptance"] for r in group),
            "strict_task_passed": sum(r["task_requirements_met"] for r in group),
            "latency_median_seconds_all_runs": statistics.median(times),
            "latency_range_seconds": [min(times), max(times)],
            "observed_input_tokens": sum(r["observed_tokens"]["input_tokens"] for r in group),
            "observed_output_tokens": sum(r["observed_tokens"]["output_tokens"] for r in group),
            "cache_read_tokens": sum(r["cache_read_tokens"] for r in group),
            "usage_missing_calls": missing, "all_call_usage_observed": missing == 0,
            "search_calls": sum(r["search_calls"] for r in group),
            "compression_truncated_calls": sum(r["compression_truncated_calls"] for r in group),
            "final_truncated_runs": sum(r["final_truncated"] for r in group),
            "failure_reasons": dict(Counter(reason for r in group for reason in r["failed_checks"])),
        }
    source_intact = all(hashlib.sha256(Path(p).read_bytes()).hexdigest() == digest
                        for p, digest in original["source_hashes"].items())
    result = {"baseline_commit": original["baseline_commit"], "groups": groups, "pairs": pairs,
              "rows": rows, "same_settings": True, "production_sources_unchanged": source_intact,
              "primary_gate": "existing <=800 CJK mechanical gate, not semantic quality",
              "task_audit": "additional audit of original request <=500 CJK and >=2 official cited documents",
              "warning": "n=4 per version; live search, model outputs and caches vary; no causal quality/speed/cost claim"}
    (folder / "analysis.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="logs/experiments/research")
    args = parser.parse_args()
    report = analyze(Path(args.input))
    print(json.dumps({"groups": report["groups"], "pairs": report["pairs"],
                      "same_settings": report["same_settings"], "production_sources_unchanged": report["production_sources_unchanged"]}, ensure_ascii=False, indent=2))
