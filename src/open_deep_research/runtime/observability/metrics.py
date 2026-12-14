"""从单次JSONL提取运行摘要；不将可恢复工具失败等同于整个研究失败。"""

import json
from collections import Counter
from pathlib import Path


def summarize_trace(path: str | Path) -> dict:
    """汇总状态、节点耗时、Runtime错误及可取得的模型usage。

节点可能嵌套，耗时不相加当总耗时；总耗时取根调用。日志残缺或未观察到
模型usage时明确保留unknown/None，不能用零冒充完整测量。
"""
    events, invalid = [], 0
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            invalid += 1
    terminal = [event for event in events if event.get("event") in {"end", "tool_result"}]
    roots = [event for event in terminal if event.get("kind") == "run"]
    root = roots[-1] if roots else {}
    tools = [event for event in terminal if event.get("kind") == "tool_runtime"]
    models = [event for event in terminal if event.get("kind") == "model"]
    missing = sum(bool(event.get("usage_missing", True)) for event in models)
    return {"run_id": root.get("run_id", events[0].get("run_id") if events else None),
            "status": root.get("status", "incomplete"), "elapsed_ms": root.get("elapsed_ms"),
            "invalid_lines": invalid,
            "node_executions": [{key: event.get(key) for key in ("node", "span_id", "parent_span_id", "status", "elapsed_ms", "error_code")}
                                for event in terminal if event.get("kind") == "node"],
            "tool_runtime_calls": len(tools),
            "tool_runtime_errors": dict(Counter(event["error_code"] for event in tools if event.get("error_code"))),
            "model_errors": dict(Counter(event["error_code"] for event in models if event.get("error_code"))),
            "failed_spans": [{key: event.get(key) for key in ("kind", "node", "span_id", "parent_span_id", "status", "error_code")}
                             for event in terminal if event.get("status") in {"error", "cancelled"}],
            "model_calls": len(models), "model_usage_missing": missing,
            "model_usage": {key: sum(event[key] for event in models) if models and not missing else None
                            for key in ("input_tokens", "output_tokens", "total_tokens")}}
