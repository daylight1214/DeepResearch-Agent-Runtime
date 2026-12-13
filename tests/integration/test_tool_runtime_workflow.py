"""验证原 Researcher 节点和编译子图接入 Runtime 后的消息与路由契约。"""

import asyncio
import json

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from open_deep_research import deep_researcher
from open_deep_research.utils import think_tool
from open_deep_research.state import ResearchComplete


@pytest.mark.parametrize("finish", [False, True])
def test_researcher_handles_unknown_tool_without_losing_successful_calls(monkeypatch, finish):
    """真实 think_tool 与未知工具混合执行，分别验证继续研究和压缩路由。"""
    async def tools(_):
        return [think_tool]

    monkeypatch.setattr(deep_researcher, "get_all_tools", tools)
    calls = [
        {"name": "think_tool", "args": {"reflection": "Plan the next search"}, "id": "good"},
        {"name": "unknown", "args": {}, "id": "bad"},
    ]
    config = {"configurable": {"max_react_tool_calls": 3}}
    state = {"researcher_messages": [AIMessage(content="", tool_calls=calls)],
             "tool_call_iterations": 3 if finish else 1}
    command = asyncio.run(deep_researcher.researcher_tools(state, config))
    assert command.goto == ("compress_research" if finish else "researcher")
    messages = command.update["researcher_messages"]
    assert [m.tool_call_id for m in messages] == ["good", "bad"]
    assert messages[0].status == "success" and "Plan" in messages[0].content
    assert messages[1].status == "error"
    assert json.loads(messages[1].content)["error"]["code"] == "unknown_tool"


def test_no_tool_call_keeps_original_compression_route():
    """模型没有提出工具调用时，保留原有的提前压缩行为。"""
    result = asyncio.run(deep_researcher.researcher_tools(
        {"researcher_messages": [AIMessage(content="Research finished")]}, {},
    ))
    assert result.goto == "compress_research"


def test_research_complete_marker_retains_termination_semantics(monkeypatch):
    """真实 ResearchComplete 标记工具正常执行后，仍应结束研究进入压缩。"""
    async def tools(_):
        return [tool(ResearchComplete)]

    monkeypatch.setattr(deep_researcher, "get_all_tools", tools)
    result = asyncio.run(deep_researcher.researcher_tools({
        "researcher_messages": [AIMessage(content="", tool_calls=[
            {"name": "ResearchComplete", "args": {}, "id": "done"},
        ])], "tool_call_iterations": 1,
    }, {}))
    assert result.goto == "compress_research"
    assert result.update["researcher_messages"][0].status == "success"


def test_compiled_researcher_graph_recovers_and_finishes(monkeypatch):
    """固定模型回复，驱动真实编译子图完成“工具失败→继续研究→压缩结束”。"""
    from langchain_core.messages import HumanMessage, ToolMessage
    from langchain_core.runnables import RunnableLambda

    stages = []

    async def tools(_):
        return [think_tool, tool(ResearchComplete)]

    def research(messages):
        if not stages:
            stages.append("research")
            return AIMessage(content="", tool_calls=[
                {"name": "unknown", "args": {}, "id": "bad"},
                {"name": "think_tool", "args": {"reflection": "Evidence plan"}, "id": "good"},
            ])
        results = {m.tool_call_id: m for m in messages if isinstance(m, ToolMessage)}
        assert results["bad"].status == "error"
        assert results["good"].status == "success"
        stages.append("recover")
        return AIMessage(content="", tool_calls=[
            {"name": "ResearchComplete", "args": {}, "id": "done"},
        ])

    def compress(messages):
        # 结束研究后工具观察变成只读证据；实时Runtime仍已正确执行ResearchComplete。
        assert not any(isinstance(m, ToolMessage) for m in messages)
        assert any("ResearchComplete" in str(m.content) for m in messages)
        stages.append("compress")
        return AIMessage(content="Validated research notes")

    class ScriptedModel:
        """只替换模型回复；节点、Runtime、真实工具和图调度都照常执行。"""
        def bind_tools(self, _):
            return RunnableLambda(research)

        def with_config(self, _):
            return RunnableLambda(compress)

    monkeypatch.setattr(deep_researcher, "get_all_tools", tools)
    monkeypatch.setattr(deep_researcher, "configurable_model", ScriptedModel())
    result = asyncio.run(deep_researcher.researcher_subgraph.ainvoke({
        "research_topic": "Local acceptance fixture",
        "researcher_messages": [HumanMessage(content="Collect evidence")],
        "tool_call_iterations": 0,
    }, {"recursion_limit": 10}))
    # 验收不只检查有返回值，还检查恢复路径、压缩产物及原始研究笔记。
    assert stages == ["research", "recover", "compress"]
    assert result["compressed_research"] == "Validated research notes"
    assert '"unknown_tool"' in result["raw_notes"][0]
    assert "Evidence plan" in result["raw_notes"][0]
