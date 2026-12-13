"""检查实验确实切换了调度实现，避免只改标签而两组执行同一份代码。"""

import asyncio

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda

from scripts.benchmark_research import baseline_graph
from open_deep_research import deep_researcher as workflow
from open_deep_research.utils import think_tool


def test_live_experiment_uses_distinct_old_and_current_dispatch(monkeypatch):
    """共享固定模型和真实工具时，旧组应抛 KeyError，新组可携错误结果进入压缩。"""
    async def tools(_):
        return [think_tool]

    class Model:
        def bind_tools(self, tools):
            return RunnableLambda(lambda _: AIMessage(content="", tool_calls=[
                {"name": "unknown", "args": {}, "id": "bad"},
                {"name": "think_tool", "args": {"reflection": "fixture"}, "id": "good"},
            ]))

        def with_config(self, config):
            return RunnableLambda(lambda _: AIMessage(content="fixture notes"))

    monkeypatch.setattr(workflow, "get_all_tools", tools)
    monkeypatch.setattr(workflow, "configurable_model", Model())
    legacy, _ = baseline_graph("be9e0f3")
    state = {"research_topic": "fixture", "researcher_messages": [HumanMessage(content="fixture")]}
    config = {"configurable": {"max_react_tool_calls": 1}}
    with pytest.raises(KeyError):
        asyncio.run(legacy.ainvoke(state, config))
    current = asyncio.run(workflow.researcher_subgraph.ainvoke(state, config))
    assert current["compressed_research"] == "fixture notes"
    assert '"unknown_tool"' in current["raw_notes"][0]
