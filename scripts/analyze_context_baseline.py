"""汇总真实用量、重复输入和外部复核记录；不把编号/引用检查当作事实评分。"""

import argparse
import hashlib
import json
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path


def stage_totals(calls):
    """按节点汇总实际观测用量；缺失 usage 单独披露，不伪造 Token。"""
    totals = defaultdict(lambda: {"calls": 0, "observed_input_tokens": 0, "observed_output_tokens": 0,
                                  "usage_missing": 0, "repeated_tool_utf8_bytes": 0})
    for call in calls:
        item = totals[call.get("node") or "unknown"]
        item["calls"] += 1
        usage = call.get("usage")
        if usage is None:
            item["usage_missing"] += 1
        else:
            item["observed_input_tokens"] += usage["input_tokens"]
            item["observed_output_tokens"] += usage["output_tokens"]
        item["repeated_tool_utf8_bytes"] += (call.get("input_profile") or {}).get("repeated_tool_utf8_bytes", 0)
    for item in totals.values():
        observed_calls = item["calls"] - item["usage_missing"]
        item["mean_observed_input_tokens"] = item["observed_input_tokens"] / observed_calls if observed_calls else None
    return dict(totals)


def contains_tool_protocol(text):
    """精确识别本轮观测的 DSML 工具文本；只是异常形态信号，不是事实判定器。"""
    return bool(re.search(r"<(?:｜|\|)+DSML(?:｜|\|)+\s+(?:calls|invoke)\b", text))


def validate_review(review, facts, report, notes):
    """复核记录绑定实际产物及每项标准，防止错配报告或漏项后得到虚高分数。"""
    if review["report_sha256"] != hashlib.sha256(report.encode()).hexdigest():
        raise ValueError("Review report hash mismatch")
    if review["compressed_sha256"] != hashlib.sha256(notes.encode()).hexdigest():
        raise ValueError("Review notes hash mismatch")
    keys = {f["id"] for f in facts}
    if set(review["report_facts"]) != keys or set(review["note_facts"]) != keys:
        raise ValueError("Review must cover each predefined criterion exactly once")
    labels = {"supported", "incorrect", "unsupported", "ambiguous", "missing"}
    if any(item["status"] not in labels or not isinstance(item["citation_supported"], bool)
           for item in review["report_facts"].values()) or any(label not in labels for label in review["note_facts"].values()):
        raise ValueError("Invalid review label")
    return {"report_supported_facts": sum(item["status"] == "supported" and item["citation_supported"]
                                         for item in review["report_facts"].values()),
            "notes_supported_facts": sum(label == "supported" for label in review["note_facts"].values()),
            "criteria": len(keys), "report_labels": dict(Counter(item["status"] for item in review["report_facts"].values()))}


def analyze(folder, review_path, previous):
    """读取不可变实验产物；统计普通/重复条件和上一轮完整研究的节点账目。"""
    folder = Path(folder)
    meta = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    corpus_bytes = (folder / "corpus.json").read_bytes()
    corpus = json.loads(corpus_bytes)
    if hashlib.sha256(corpus_bytes).hexdigest() != meta["corpus_sha256"]:
        raise ValueError("Corpus changed after experiment")
    review = json.loads(Path(review_path).read_text(encoding="utf-8")) if review_path else None
    if review and review["corpus_sha256"] != meta["corpus_sha256"]:
        raise ValueError("Review corpus hash mismatch")
    rows, calls_by_variant = [], defaultdict(list)
    for repeat in range(meta["repeats"]):
        for variant in meta["variants"]:
            location = folder / str(repeat) / variant
            data = json.loads((location / "evidence.json").read_text(encoding="utf-8"))
            report = (location / "report.md").read_text(encoding="utf-8")
            notes = (location / "compressed.md").read_text(encoding="utf-8")
            if data["report_sha256"] != hashlib.sha256(report.encode()).hexdigest():
                raise ValueError("Experiment report changed")
            calls_by_variant[variant].extend(data["model_calls"])
            row = {"repeat": repeat, "variant": variant, "engineering_passed": data["engineering_passed"],
                   "elapsed_seconds": data["elapsed_seconds"], "error_type": data["error_type"],
                   "note_contains_tool_protocol": contains_tool_protocol(notes),
                   "history_profile": data["history_profile"], "review": None}
            if review:
                row["review"] = validate_review(review["trials"][f"{repeat}/{variant}"], corpus["facts"], report, notes)
            rows.append(row)
    groups = {}
    for variant, calls in calls_by_variant.items():
        selected = [r for r in rows if r["variant"] == variant]
        groups[variant] = {"runs": len(selected), "engineering_passes": sum(r["engineering_passed"] for r in selected),
                           "protocol_note_runs": sum(r["note_contains_tool_protocol"] for r in selected),
                           "median_elapsed_seconds": statistics.median(r["elapsed_seconds"] for r in selected),
                           "stages": stage_totals(calls)}
    previous_groups = {}
    if previous:
        for variant in ["baseline", "current"]:
            paths = sorted(Path(previous).glob(f"*/*/{variant}/evidence.json"))
            if not paths:
                raise FileNotFoundError("Previous paired experiment evidence not found")
            calls = [c for path in paths for c in json.loads(path.read_text(encoding="utf-8"))["model_calls"]]
            previous_groups[variant] = {"runs": len(paths), "stages": stage_totals(calls)}
    return {"fixed_history": groups, "rows": rows, "previous_full_research": previous_groups,
            "review_method": review["reviewer_kind"] if review else "not_reviewed",
            "independent_human_review": review.get("independent_human_review", False) if review else False,
            "scope": meta["scope"], "warning": "Baseline only; no optimized Context Manager group. Byte redundancy is not token savings or proof of semantic quality."}


def main():
    """默认只分析新资料；可同时加载上一轮完整研究账目，拒绝覆盖分析文件。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="logs/context-baseline/fixed")
    parser.add_argument("--review")
    parser.add_argument("--previous", default="logs/refinement/paired")
    parser.add_argument("--output", type=Path, default=Path("logs/context-baseline/analysis.json"))
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError("Choose a new output file; previous analysis is preserved")
    result = analyze(args.input, args.review, args.previous)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
