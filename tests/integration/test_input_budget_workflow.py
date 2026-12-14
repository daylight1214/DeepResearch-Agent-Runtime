"""在真实压缩节点验收预算和来源状态；固定模型替身，不产生API费用。"""

import asyncio

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda

from open_deep_research import deep_researcher as workflow
from open_deep_research.runtime.context import CompressionInputBudgetError
from scripts.benchmark_context_baseline import build_history, load_corpus


def test_node_keeps_all_facts_sources_and_raw_notes_under_budget(monkeypatch):
    """成功输入保留八项证据；状态记录明确标为估算值而不是实际usage。"""
    corpus = load_corpus()
    history = build_history(corpus, 4)
    original = [message.model_dump() for message in history]
    def model(messages):
        assert all(fact["statement"] in messages[1].content for fact in corpus["facts"])
        return AIMessage(content="完整笔记")
    monkeypatch.setattr(workflow, "configurable_model", RunnableLambda(model))
    result = asyncio.run(workflow.compress_research({"researcher_messages": history, "research_topic": corpus["task"]},
        {"configurable": {"compression_context_format": "compact", "compression_input_token_budget": 24000}}))
    metadata = result["compression_context"]
    assert 0 < metadata["estimated_input_tokens"] <= metadata["input_token_budget"] == 24000
    assert metadata["input_estimation_utf8_bytes_v1"] == 1 and metadata["compact_format"] == 1
    assert result["source_urls"] == corpus["source_urls"]
    assert result["raw_notes"][0].count(corpus["facts"][0]["statement"]) == 4
    assert [message.model_dump() for message in history] == original


@pytest.mark.parametrize("content,reason", [
    ("独有证据" * 10000, "input_budget_exceeded"),
    ([{"type": "image_url", "image_url": {"url": "https://example.org/a"}}], "unsupported_input_content"),
])
def test_node_rejects_before_model_call_without_mutation(monkeypatch, content, reason):
    """超长/无法估算时明确拒绝，不能吞掉错误或裁剪成看似成功的笔记。"""
    history = [HumanMessage(content=content)]
    original = history[0].model_dump()
    def forbidden(_):
        pytest.fail("模型不得被调用")
    monkeypatch.setattr(workflow, "configurable_model", RunnableLambda(forbidden))
    with pytest.raises(CompressionInputBudgetError) as caught:
        asyncio.run(workflow.compress_research({"researcher_messages": history},
            {"configurable": {"compression_input_token_budget": 6000}}))
    assert caught.value.reason == reason and caught.value.attempts == 0
    assert history[0].model_dump() == original


def test_input_budget_failure_is_not_swallowed_by_supervisor(monkeypatch):
    """子研究的预算拒绝必须穿过旧Supervisor兜底，不能接着生成成功报告。"""
    async def fail(_):
        raise CompressionInputBudgetError(reason="input_budget_exceeded", estimate=7000,
            budget=6000, attempts=0, output_tokens_budget=100)
    monkeypatch.setattr(workflow, "researcher_subgraph", RunnableLambda(fail))
    state = {"supervisor_messages": [AIMessage(content="", tool_calls=[{
        "name": "ConductResearch", "id": "research", "args": {"research_topic": "task"},
    }])], "research_iterations": 1, "research_brief": "task"}
    with pytest.raises(CompressionInputBudgetError):
        asyncio.run(workflow.supervisor_tools(state, {}))
