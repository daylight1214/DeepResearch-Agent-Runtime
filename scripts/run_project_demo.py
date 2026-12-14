"""五模块串联演示：真实主图/HTTP MCP/SQLite/日志，固定模型，无外部API费用。

连续运行两个独立任务观察记忆复用；这是工程链路验收，不是真实研究质量评测。
"""

import argparse
import asyncio
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableLambda

from open_deep_research import deep_researcher as workflow
from open_deep_research.configuration import Configuration
from open_deep_research.runtime.observability import ResearchTracer, summarize_trace
from open_deep_research.state import ResearchQuestion

if __package__:
    from .run_mcp_demo import local_mcp_server
else:
    from run_mcp_demo import local_mcp_server


async def experiment(directory: Path) -> dict:
    """仅替换模型，其他模块照常执行；输出只保存状态与计数。"""
    rows, contexts = [], []
    controlled = {field.upper() for field in Configuration.model_fields}
    environment = {key: value for key, value in os.environ.items() if key not in controlled}
    environment["MEMORY_DB_PATH"] = str(directory / "memory.sqlite3")
    async with local_mcp_server() as (url, observed, server):
        for index in [1, 2]:
            supervisor = FakeMessagesListChatModel(responses=[
                AIMessage(content="", tool_calls=[{"name": "ConductResearch", "id": "research", "args": {"research_topic": "MCP arithmetic"}}]),
                AIMessage(content="", tool_calls=[{"name": "ResearchComplete", "id": "finish", "args": {}}]),
            ])
            researcher = FakeMessagesListChatModel(responses=[
                AIMessage(content="", tool_calls=[{"name": "fixture__add", "id": "add", "args": {"value": 2}}]),
                AIMessage(content="", tool_calls=[{"name": "ResearchComplete", "id": "done", "args": {}}]),
            ])
            compressor = FakeMessagesListChatModel(responses=[AIMessage(content="本地MCP add计算2+1得到3。")])
            writer = FakeMessagesListChatModel(responses=[AIMessage(content="工程演示结果：本地MCP计算2+1=3。这是固定模型演示，不是真实研究报告。")])
            class Model:
                """按主流程选择固定回复，SDK仍执行正常模型回调。"""
                configured = 0
                def bind_tools(self, tools):
                    names = {getattr(item, "__name__", getattr(item, "name", "")) for item in tools}
                    return supervisor if "ConductResearch" in names else researcher
                def with_config(self, config):
                    self.configured += 1
                    if self.configured == 1:
                        async def compress(messages, config):
                            # 核对实际MCP返回值，不能靠固定报告中写了“3”来证明工具成功。
                            payload = json.loads(messages[1].content.split("只读资料JSON：\n", 1)[1].split("\n\n资料结束。", 1)[0])
                            contexts.append({"readonly": not any(isinstance(message, ToolMessage) for message in messages),
                                             "tool_evidence_present": any(record.get("kind") == "tool_evidence"
                                                 and record.get("tool_name") == "fixture__add" and record.get("text", "").strip() == "3"
                                                 for record in payload["records"])})
                            return await compressor.ainvoke(messages, config=config)
                        return RunnableLambda(compress).with_config(config)
                    return writer.with_config(config)
            tracer = ResearchTracer(directory / "traces")
            config = {"recursion_limit": 30, "callbacks": [tracer], "configurable": {
                "allow_clarification": False, "search_api": "none", "memory_enabled": True,
                "langgraph_auth_user_id": "demo-user", "thread_id": f"task-{index}",
                "compression_context_format": "compact", "compression_input_token_budget": 24000,
                "mcp_servers": [{"name": "fixture", "url": url, "tools": ["add"]}],
                "mcp_discovery_strict": True,
            }}
            with patch.dict(os.environ, environment, clear=True), patch.object(workflow, "configurable_model", Model()), \
                 patch.object(workflow, "with_validated_structured_output", lambda *a, **k: RunnableLambda(
                     lambda _: ResearchQuestion(research_brief="MCP arithmetic"))):
                result = await workflow.deep_researcher.ainvoke({"messages": [HumanMessage(content="验证本地MCP计算并复用相关研究") ]}, config)
            rows.append({"task": index, "report_returned": "2+1=3" in result.get("final_report", ""),
                         "memory_hits": len(result.get("memory_retrieved_ids", [])),
                         "memory_saved": result.get("memory_write_status") == "saved",
                         "historical_urls_not_current_evidence": result.get("source_urls", []) == [],
                         "trace_dropped_events": tracer.dropped_events})
        # 同一事件循环给SDK释放短会话的清理任务机会，不改变工具/发现超时。
        for _ in range(100):
            if observed.initializes == observed.deletes and not server.session_manager._server_instances:
                break
            await asyncio.sleep(0.01)
        sessions_closed = observed.initializes == observed.deletes and not server.session_manager._server_instances
        session_counts = {"initialize": observed.initializes, "delete": observed.deletes}
    summaries = [summarize_trace(path) for path in sorted((directory / "traces").glob("*.jsonl"))]
    checks = {"both_reports_returned": all(row["report_returned"] for row in rows),
              "cross_task_memory_reused": rows[0]["memory_hits"] == 0 and rows[1]["memory_hits"] == 1 and all(row["memory_saved"] for row in rows),
              "context_and_evidence_separation": len(contexts) == 2 and all(all(item.values()) for item in contexts)
                  and all(row["historical_urls_not_current_evidence"] for row in rows),
              "mcp_sessions_closed": sessions_closed,
              "two_correlated_traces": len(summaries) == 2 and all(summary["status"] == "ok" and summary["tool_runtime_calls"] >= 2 for summary in summaries),
              "actual_tool_results_successful": all(not summary["tool_runtime_errors"] for summary in summaries),
              "no_trace_loss": all(row["trace_dropped_events"] == 0 for row in rows)}
    return {"passed": all(checks.values()), "checks": checks, "tasks": rows, "mcp_sessions": session_counts,
            "traces": summaries, "scope": "fixed models; actual graph/local HTTP MCP/runtime/context/SQLite/tracer; not live research quality"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="可选保存结果、临时记忆和日志；必须为新目录")
    args = parser.parse_args()
    if args.output_dir:
        args.output_dir.mkdir(parents=True, exist_ok=False)
        result = asyncio.run(experiment(args.output_dir))
        (args.output_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        with tempfile.TemporaryDirectory(prefix="research-project-") as folder:
            result = asyncio.run(experiment(Path(folder)))
    print(json.dumps({key: value for key, value in result.items() if key != "traces"}, ensure_ascii=False, indent=2))
    if not result["passed"]:
        raise SystemExit(1)
