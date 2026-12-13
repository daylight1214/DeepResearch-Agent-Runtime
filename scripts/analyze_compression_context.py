"""汇总压缩边界对照实验；工程门槛、事实复核和Token账目分别报告。"""

import argparse
import hashlib
import json
import statistics
from collections import defaultdict
from pathlib import Path

if __package__:
    from .analyze_context_baseline import stage_totals, validate_review
else:
    from analyze_context_baseline import stage_totals, validate_review


def analyze(folder, review_path=None):
    """仅分析指定版本的目录，不把首轮原型和最终版混成一个成功率。"""
    folder = Path(folder)
    meta = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    if hashlib.sha256((folder / "corpus.json").read_bytes()).hexdigest() != meta["corpus_sha256"]:
        raise ValueError("Corpus changed after experiment")
    corpus = json.loads((folder / "corpus.json").read_text(encoding="utf-8"))
    review = json.loads(Path(review_path).read_text(encoding="utf-8")) if review_path else None
    if review and review["corpus_sha256"] != meta["corpus_sha256"]:
        raise ValueError("Review corpus hash mismatch")
    by_group = defaultdict(list)
    rows = []
    for evidence in sorted(folder.glob("*/*/*/evidence.json")):
        data = json.loads(evidence.read_text(encoding="utf-8"))
        report = evidence.with_name("report.md").read_text(encoding="utf-8")
        notes = evidence.with_name("compressed.md").read_text(encoding="utf-8")
        for field, text in [("report_sha256", report), ("compressed_sha256", notes)]:
            if hashlib.sha256(text.encode()).hexdigest() != data[field]:
                raise ValueError("Experiment output changed")
        key = f"{data['shape']}/{data['repeat']}/{data['arm']}"
        data["review"] = validate_review(review["trials"][key], corpus["facts"], report, notes) if review else None
        data["first_compression_input_tokens"] = next(
            ((call.get("usage") or {}).get("input_tokens") for call in data["model_calls"]
             if call["node"] == "compress_research"), None,
        )
        rows.append(data)
        by_group[f"{data['shape']}/{data['arm']}"].append(data)
    expected = meta["repeats"] * (len(meta["arms"]) + 2)
    if len(rows) != expected:
        raise ValueError("Incomplete trial set; preserve partial data without calling it complete")
    groups = {}
    for key, selected in by_group.items():
        calls = [call for row in selected for call in row["model_calls"]]
        first = [row["first_compression_input_tokens"] for row in selected]
        groups[key] = {
            "runs": len(selected), "strict_passes": sum(r["strict_engineering_gate"] for r in selected),
            "original_gate_passes": sum(r["original_engineering_gate"] for r in selected),
            "accepted_protocol_runs": sum(r["notes_are_tool_protocol"] for r in selected),
            "raw_protocol_calls": sum(c.get("output_is_tool_protocol", False) for c in calls if c["node"] == "compress_research"),
            "first_compression_input_tokens": first,
            "median_first_compression_input_tokens": statistics.median(first) if all(v is not None for v in first) else None,
            "observed_input_tokens": sum((c.get("usage") or {}).get("input_tokens", 0) for c in calls),
            "observed_output_tokens": sum((c.get("usage") or {}).get("output_tokens", 0) for c in calls),
            "usage_missing": sum(c.get("usage") is None for c in calls),
            "model_calls": len(calls), "stages": stage_totals(calls),
            "notes_supported_facts": [r["review"]["notes_supported_facts"] for r in selected] if review else None,
            "report_supported_facts": [r["review"]["report_supported_facts"] for r in selected] if review else None,
        }
    return {"groups": groups, "trials": len(rows), "rows": rows,
            "review_method": review["reviewer_kind"] if review else "pending_review",
            "independent_human_review": review.get("independent_human_review", False) if review else False,
            "warning": "Small fixed-topic experiment; output protocol rejection is not general factual validation. No end-to-end search cost claim."}


def main():
    """分析保存到新文件；复核必须对应本次各自产物hash。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="logs/context-refinement/final")
    parser.add_argument("--review")
    parser.add_argument("--output", type=Path, default=Path("logs/context-refinement/analysis.json"))
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError("Choose a new output file; previous analysis is preserved")
    result = analyze(args.input, args.review)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"trials": result["trials"], "groups": result["groups"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
