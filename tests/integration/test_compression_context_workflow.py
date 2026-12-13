"""压缩上下文实际节点与实验组验收，外部模型用固定回复替代。"""

import asyncio
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableLambda

from open_deep_research import deep_researcher as workflow
from open_deep_research.runtime.context import CompressionIncompleteError
from scripts.benchmark_context_baseline import build_history, load_corpus
from scripts.benchmark_compression_context import dedup_fixture_history, load_frozen_node, make_node


# 新增测试使用可随仓库分享的最小旧源码夹具，不依赖被Git忽略的实验日志目录。
BASELINE = Path(__file__).resolve().parents[1] / "fixtures/compression_context/baseline"


def test_actual_compression_node_projects_deduplicates_and_keeps_raw_notes(monkeypatch):
    """模型只收到只读文本；来源、完整事实、原始笔记与计数同时保留。"""
    corpus = load_corpus()
    history = build_history(corpus, 4)
    def model(messages):
        assert not any(isinstance(m, ToolMessage) for m in messages)
        assert all(f["statement"] in messages[1].content for f in corpus["facts"])
        return AIMessage(content="完整笔记", response_metadata={"finish_reason": "stop"})
    monkeypatch.setattr(workflow, "configurable_model", RunnableLambda(model))
    result = asyncio.run(workflow.compress_research({"researcher_messages": history, "research_topic": corpus["task"]}, {}))
    assert result["source_urls"] == corpus["source_urls"]
    assert result["compression_context"]["removed_tool_duplicates"] == 9
    assert result["compression_context"]["retained_tool_messages"] == 3
    assert result["raw_notes"][0].count(corpus["facts"][0]["statement"]) == 4


def test_frozen_node_accepts_protocol_and_new_node_fails_bounded(monkeypatch):
    """同样协议输出真实切出新旧行为，证明实验不是仅换处理组标签。"""
    protocol = '<｜｜DSML｜｜ calls><｜｜DSML｜｜ invoke name="tool">0</｜｜DSML｜｜ invoke></｜｜DSML｜｜ calls>'
    monkeypatch.setattr(workflow, "configurable_model", RunnableLambda(lambda _: AIMessage(content=protocol)))
    legacy, _ = load_frozen_node(BASELINE)
    state = {"researcher_messages": build_history(load_corpus(), 4)}
    config = {"configurable": {"compression_model_max_tokens": 10, "compression_max_output_tokens": 10,
                                "compression_max_attempts": 2}}
    assert protocol in asyncio.run(legacy(state, config))["compressed_research"]
    with pytest.raises(CompressionIncompleteError) as caught:
        asyncio.run(workflow.compress_research(state, config))
    assert caught.value.reason == "tool_protocol" and caught.value.attempts == 2


def test_all_new_ablation_arms_share_guard_and_change_only_context_preparation(monkeypatch):
    """四个新组均调用新输出检查；输入类型/数量按预设因素变化。"""
    observed = []
    def model(messages):
        observed.append(messages)
        return AIMessage(content="notes")
    monkeypatch.setattr(workflow, "configurable_model", RunnableLambda(model))
    legacy, _ = load_frozen_node(BASELINE)
    state = {"researcher_messages": build_history(load_corpus(), 4)}
    results = {}
    for arm in ["guard_only", "dedup_only", "projection_only", "current"]:
        results[arm] = asyncio.run(make_node(arm, legacy)(state, {}))
    assert [sum(isinstance(m, ToolMessage) for m in messages) for messages in observed] == [12, 3, 0, 0]
    assert results["projection_only"]["compression_context"]["removed_tool_duplicates"] == 0
    assert results["current"]["compression_context"]["removed_tool_duplicates"] == 9
    assert results["guard_only"]["compression_context"]["readonly_projection"] == 0
    # 再用同一个坏响应确认四组共享拒绝策略，不能让某个消融组偷偷换回旧输出检查。
    monkeypatch.setattr(workflow, "configurable_model", RunnableLambda(lambda _: AIMessage(
        content="", tool_calls=[{"name": "tool", "args": {}, "id": "bad"}],
    )))
    for arm in ["guard_only", "dedup_only", "projection_only", "current"]:
        with pytest.raises(CompressionIncompleteError):
            asyncio.run(make_node(arm, legacy)(state, {"configurable": {"compression_max_attempts": 1}}))


def test_fixture_deduplication_removes_complete_pairs_and_rejects_wrong_shape():
    """去重对照也要保证协议合法；不把夹具算法宣称成生产通用工具历史清理。"""
    history = build_history(load_corpus(), 4)
    assert dedup_fixture_history(history) == build_history(load_corpus(), 1)
    malformed = history[:]
    malformed[1] = AIMessage(content="unpaired")
    with pytest.raises(ValueError):
        dedup_fixture_history(malformed)
