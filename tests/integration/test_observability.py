"""真实图/工具/模型回调的本地验收；不调用外部模型或搜索服务。"""

import asyncio
import json
from uuid import UUID

import pytest
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph

from open_deep_research.runtime import ToolRuntime
from open_deep_research.runtime.observability import ResearchTracer, configure_tracing, summarize_trace
from open_deep_research.runtime.tools.catalog import think_tool


CANARY = "SYNTHETIC_PRIVATE_PAYLOAD_8147"


def read_trace(directory):
    """只允许一个根运行文件，并解析JSON检查关联，不用字符串搜索猜执行状态。"""
    paths = list(directory.glob("*.jsonl"))
    assert len(paths) == 1
    return paths[0], [json.loads(line) for line in paths[0].read_text(encoding="utf-8").splitlines()]


def test_actual_graph_correlates_nodes_models_and_handled_tool_errors_without_payloads(tmp_path):
    """未知工具不走SDK，仍须被Runtime补记；记录错误后根运行仍可成功。"""
    tracer = ResearchTracer(tmp_path)
    model = FakeMessagesListChatModel(responses=[AIMessage(content=CANARY,
        usage_metadata={"input_tokens": 11, "output_tokens": 3, "total_tokens": 14})])
    async def tools(state, config):
        result = await ToolRuntime([think_tool]).execute_many([
            {"name": "think_tool", "id": CANARY, "args": {"reflection": CANARY}},
            {"name": CANARY, "id": "missing", "args": {"secret": CANARY}},
        ], config)
        assert result[0].ok and result[1].error_code.value == "unknown_tool"
        return state
    async def compress(state, config):
        await model.ainvoke([HumanMessage(content=CANARY)], config=config)
        return {"done": True}
    builder = StateGraph(dict)
    builder.add_node("researcher_tools", tools)
    builder.add_node("compress_research", compress)
    builder.add_edge(START, "researcher_tools")
    builder.add_edge("researcher_tools", "compress_research")
    builder.add_edge("compress_research", END)
    result = asyncio.run(builder.compile().ainvoke({"private": CANARY}, {"callbacks": [tracer]}))
    assert result == {"done": True}
    path, events = read_trace(tmp_path)
    summary = summarize_trace(path)
    assert len({event["run_id"] for event in events}) == 1
    assert all(str(UUID(event["span_id"])) == event["span_id"] for event in events)
    ids = {event["span_id"] for event in events}
    assert all(event["parent_span_id"] in ids for event in events if event["parent_span_id"])
    assert summary["status"] == "ok" and summary["tool_runtime_calls"] == 2
    assert summary["tool_runtime_errors"] == {"unknown_tool": 1}
    assert {node["node"] for node in summary["node_executions"]} == {"researcher_tools", "compress_research"}
    assert summary["model_usage"] == {"input_tokens": 11, "output_tokens": 3, "total_tokens": 14}
    assert CANARY not in path.read_text(encoding="utf-8")
    assert not tracer._active and tracer.dropped_events == 0


@pytest.mark.parametrize("mode", ["failure", "cancel"])
def test_failed_or_cancelled_node_closes_root_without_exception_text(tmp_path, mode):
    """记录节点和根失败/取消，原异常继续传播；不能把可观测性变成错误吞噬器。"""
    tracer = ResearchTracer(tmp_path)
    started = asyncio.Event()
    async def work(state):
        if mode == "failure":
            raise ValueError(CANARY)
        started.set()
        await asyncio.Event().wait()
    builder = StateGraph(dict)
    builder.add_node("compress_research", work)
    builder.add_edge(START, "compress_research")
    builder.add_edge("compress_research", END)
    async def run():
        task = asyncio.create_task(builder.compile().ainvoke({}, {"callbacks": [tracer]}))
        if mode == "cancel":
            await started.wait()
            task.cancel()
        with pytest.raises(ValueError if mode == "failure" else asyncio.CancelledError):
            await task
    asyncio.run(run())
    path, events = read_trace(tmp_path)
    summary = summarize_trace(path)
    expected = "error" if mode == "failure" else "cancelled"
    assert summary["status"] == expected
    assert any(node["node"] == "compress_research" and node["status"] == expected for node in summary["node_executions"])
    assert CANARY not in path.read_text(encoding="utf-8")
    assert not tracer._active


def test_timeout_result_is_not_misreported_as_success(tmp_path):
    """超时由Runtime转换为结果，不能仅靠SDK异常回调猜最后状态。"""
    @tool
    async def slow(text: str) -> str:
        """测试异步取消与超时，不访问网络。"""
        await asyncio.Event().wait()
    tracer = ResearchTracer(tmp_path)
    async def work(state, config):
        result = await ToolRuntime([slow], timeout_seconds=0.05).execute(
            {"name": "slow", "id": "slow", "args": {"text": CANARY}}, config)
        assert result.error_code.value == "timeout"
        return state
    asyncio.run(RunnableLambda(work).ainvoke({}, {"callbacks": [tracer]}))
    path, _ = read_trace(tmp_path)
    assert summarize_trace(path)["tool_runtime_errors"] == {"timeout": 1}


def test_concurrent_runs_do_not_mix_and_missing_usage_is_unknown(tmp_path):
    """共享handler时按根UUID隔离；模型未给usage时不能填零冒充实际测量。"""
    tracer = ResearchTracer(tmp_path)
    async def one():
        model = FakeMessagesListChatModel(responses=[AIMessage(content=CANARY)])
        async def work(state, config):
            await model.ainvoke([HumanMessage(content=CANARY)], config=config)
            return state
        return await RunnableLambda(work).ainvoke({}, {"callbacks": [tracer]})
    async def run():
        await asyncio.gather(one(), one())
    asyncio.run(run())
    paths = list(tmp_path.glob("*.jsonl"))
    assert len(paths) == 2
    for path in paths:
        events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        assert len({event["run_id"] for event in events}) == 1
        summary = summarize_trace(path)
        assert summary["status"] == "ok" and summary["model_usage_missing"] == 1
        assert summary["model_usage"]["total_tokens"] is None
    assert not tracer._active


def test_logging_failure_and_disabled_mode_leave_business_unchanged(tmp_path, monkeypatch):
    """追踪目录不可写时降级，关闭自动开关时不包装图；已有回调仍正常执行。"""
    blocked = tmp_path / "file"
    blocked.write_text("not a directory", encoding="utf-8")
    tracer = ResearchTracer(blocked)
    counted = []
    class Existing(AsyncCallbackHandler):
        async def on_chain_end(self, outputs, **kwargs):
            counted.append(1)
    graph = RunnableLambda(lambda state: {"ok": True})
    result = asyncio.run(graph.ainvoke({}, {"callbacks": [tracer, Existing()]}))
    assert result == {"ok": True} and counted and tracer.dropped_events > 0
    monkeypatch.delenv("RESEARCH_TRACE_ENABLED", raising=False)
    assert configure_tracing(graph) is graph
    monkeypatch.setenv("RESEARCH_TRACE_ENABLED", "true")
    monkeypatch.setenv("RESEARCH_TRACE_DIR", str(tmp_path / "enabled"))
    assert asyncio.run(configure_tracing(graph).ainvoke({})) == {"ok": True}
    path, _ = read_trace(tmp_path / "enabled")
    assert summarize_trace(path)["status"] == "ok"


def test_production_researcher_graph_trace_comparison(tmp_path):
    """真实项目子图包含未知工具恢复与压缩，检验接入不只在微型测试图生效。"""
    from scripts.run_trace_demo import experiment

    result = asyncio.run(experiment(tmp_path))
    assert result["passed"], result["checks"]
