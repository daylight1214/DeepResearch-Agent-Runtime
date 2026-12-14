"""本地追踪前后演示及JSONL汇总：真实Researcher子图、真实工具，固定模型。

不读取.env、不调用外部API。日志开关不改变研究结果，只增加可关联的执行记录。
可用--summary查看一次真实启用追踪后生成的JSONL文件。
"""

import argparse
import asyncio
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool

from open_deep_research import deep_researcher as workflow
from open_deep_research.runtime.observability import ResearchTracer, summarize_trace
from open_deep_research.runtime.tools.catalog import think_tool
from open_deep_research.state import ResearchComplete


async def experiment(directory: Path) -> dict:
    """使用同一故障恢复轨迹比较开关；模型只重放回复，不制造真实usage。"""
    rows, outputs = [], []
    for enabled in [False, True]:
        tracer = ResearchTracer(directory)
        researcher = FakeMessagesListChatModel(responses=[
            AIMessage(content="", tool_calls=[
                {"name": "missing_tool", "id": "missing", "args": {}},
                {"name": "think_tool", "id": "reflect", "args": {"reflection": "继续整理证据"}},
            ]),
            AIMessage(content="", tool_calls=[{"name": "ResearchComplete", "id": "done", "args": {}}]),
        ])
        compressor = FakeMessagesListChatModel(responses=[AIMessage(content="固定演示研究笔记，非真实模型质量实验。")])
        class Model:
            """保留框架模型回调，仅将外部提供方替换成本地回复序列。"""
            def bind_tools(self, tools):
                return researcher
            def with_config(self, config):
                return compressor.with_config(config)
        async def tools(config):
            return [think_tool, tool(ResearchComplete)]
        with patch.object(workflow, "configurable_model", Model()), patch.object(workflow, "get_all_tools", tools):
            result = await workflow.researcher_subgraph.ainvoke({
                "research_topic": "本地追踪演示", "researcher_messages": [HumanMessage(content="整理资料")],
                "tool_call_iterations": 0,
            }, {"recursion_limit": 15, "callbacks": [tracer] if enabled else []})
        outputs.append(result["compressed_research"])
        paths = list(directory.glob("*.jsonl"))
        summary = summarize_trace(paths[0]) if enabled and len(paths) == 1 else None
        rows.append({"enabled": enabled, "trace_files": len(paths), "summary": summary,
                     "dropped_events": tracer.dropped_events, "active_spans_after_run": len(tracer._active)})
    summary = rows[1]["summary"] or {}
    checks = {"same_business_output": outputs[0] == outputs[1],
              "baseline_no_local_trace": rows[0]["trace_files"] == 0,
              "new_single_correlated_trace": rows[1]["trace_files"] == 1 and summary.get("status") == "ok",
              "unknown_tool_located": summary.get("tool_runtime_errors") == {"unknown_tool": 1},
              "model_calls_visible_without_fake_usage": summary.get("model_calls") == 3 and summary.get("model_usage_missing") == 3,
              "closed_without_loss": rows[1]["dropped_events"] == rows[1]["active_spans_after_run"] == 0}
    return {"passed": all(checks.values()), "checks": checks, "rows": rows,
            "scope": "actual compiled researcher graph + real local tools + fake models; no performance/quality improvement claim"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--output-dir", type=Path, help="保存演示JSONL和对照结果；目录必须全新")
    options.add_argument("--summary", type=Path, help="汇总已有单次运行JSONL")
    args = parser.parse_args()
    if args.summary:
        print(json.dumps(summarize_trace(args.summary), ensure_ascii=False, indent=2))
    else:
        if args.output_dir:
            args.output_dir.mkdir(parents=True, exist_ok=False)
            result = asyncio.run(experiment(args.output_dir))
            (args.output_dir / "comparison.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            with tempfile.TemporaryDirectory(prefix="research-trace-") as folder:
                result = asyncio.run(experiment(Path(folder)))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if not result["passed"]:
            raise SystemExit(1)
