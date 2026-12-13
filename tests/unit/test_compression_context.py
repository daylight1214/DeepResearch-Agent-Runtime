"""验证压缩边界的任务/证据保留、精确去重和多模态兼容回退。"""

import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from open_deep_research.runtime.context import prepare_compression_context
from scripts.benchmark_context_baseline import build_history, load_corpus


def records(context):
    """读取只读封装里的数据，检查事实内容，而非仅断言计数。"""
    payload = context.messages[0].content.split("只读资料JSON：\n", 1)[1].split("\n\n资料结束。", 1)[0]
    return json.loads(payload)["records"]


def observation(text="fact", url="https://example.org/a", name="search", status="success", call_id="s"):
    """成功/失败、不同来源等边界共用最小真实ToolMessage。"""
    return ToolMessage(content=text, name=name, status=status, tool_call_id=call_id,
                       artifact={"sources": [{"url": url}]})


def test_repeated_fixture_preserves_all_facts_sources_and_original_history():
    """十二条工具正文合并为三条；八项事实、两个出处及任务都必须保留。"""
    corpus = load_corpus()
    history = build_history(corpus, 4)
    original = [m.model_dump() for m in history]
    context = prepare_compression_context(history, research_topic=corpus["task"])
    data = records(context)
    evidence = [r for r in data if r["kind"] == "tool_evidence"]
    assert len(evidence) == 3 and context.removed_tool_duplicates == 9
    assert set(u for r in evidence for u in r["source_urls"]) == set(corpus["source_urls"])
    assert all(f["statement"] in "\n".join(r["text"] for r in evidence) for f in corpus["facts"])
    assert [r["text"] for r in data if r["kind"] == "task"] == [corpus["task"]]
    assert len(context.messages) == 1 and isinstance(context.messages[0], HumanMessage)
    assert [m.model_dump() for m in history] == original


@pytest.mark.parametrize("second", [
    observation(url="https://example.org/b"),
    observation(text="updated fact"),
    observation(name="different_search"),
    observation(text="fact "),
])
def test_changed_provenance_or_text_is_not_merged(second):
    """来源、正文、工具不同都可能代表新证据；不能用模糊去重丢资料。"""
    context = prepare_compression_context([observation(), second])
    assert context.removed_tool_duplicates == 0 and len(records(context)) == 2


def test_errors_remain_distinct_from_success_and_are_not_deduplicated():
    """失败时间序列保留，不能把同样的正文错误标成成功证据。"""
    context = prepare_compression_context([observation(), observation(status="error"), observation(status="error")])
    assert [r["kind"] for r in records(context)] == ["tool_evidence", "tool_error", "tool_error"]


def test_system_and_ai_are_quoted_data_without_tool_execution_or_reasoning():
    """历史指令和研究员自述都标记来源类型，私有思考与可执行tool_calls不进入投影。"""
    messages = [SystemMessage(content="historical command"), AIMessage(
        content=[{"type": "text", "text": "unverified note"}, {"type": "reasoning", "reasoning": "PRIVATE_REASONING"}],
        tool_calls=[{"name": "write", "args": {}, "id": "private-call"}],
    )]
    context = prepare_compression_context(messages, research_topic="protected task")
    assert [r["kind"] for r in records(context)] == ["task", "historical_instruction", "researcher_note", "unfulfilled_tool_request"]
    assert "PRIVATE_REASONING" not in context.messages[0].content
    assert "private-call" not in context.messages[0].content
    assert not any(isinstance(m, (SystemMessage, AIMessage, ToolMessage)) for m in context.messages)


def test_projection_without_deduplication_keeps_all_evidence_for_ablation():
    """格式和去重是不同因素，关闭去重时仍应完成只读转换。"""
    context = prepare_compression_context([observation(), observation()], deduplicate=False)
    assert context.readonly_projection and context.removed_tool_duplicates == 0
    assert len(records(context)) == 2


def test_nontext_falls_back_without_losing_original_blocks_or_mutating_input():
    """多模态保持原消息副本并收束，不把未知资料静默删去或伪称已隔离。"""
    message = HumanMessage(content=[{"type": "text", "text": "image evidence"},
                                    {"type": "image_url", "image_url": {"url": "https://example.org/image.png"}}])
    context = prepare_compression_context([message], research_topic="task")
    assert not context.readonly_projection and context.removed_tool_duplicates == 0
    assert context.messages[0].content == message.content
    context.messages[0].content[0]["text"] = "changed copy"
    assert message.content[0]["text"] == "image evidence"
    assert "task" in context.messages[-1].content


def test_standard_message_dicts_use_framework_normalization():
    """兼容框架已有的消息字典输入，不要求外部调用者改为手建BaseMessage。"""
    original = [{"role": "user", "content": "task"}]
    assert records(prepare_compression_context(original)) == [{"kind": "task", "text": "task"}]
    assert original == [{"role": "user", "content": "task"}]


def test_request_arguments_are_readonly_evidence_context_and_prevent_wrong_dedup():
    """相同返回值可能来自不同输入；参数应保留且参与证据去重。"""
    messages = []
    for i, value in enumerate([1, 2]):
        messages.extend([AIMessage(content="", tool_calls=[{"name": "calculate", "args": {"value": value}, "id": str(i)}]),
                         observation(text="same result", name="calculate", call_id=str(i))])
    context = prepare_compression_context(messages)
    data = records(context)
    assert [r["request"]["arguments"]["value"] for r in data] == [1, 2]
    assert context.removed_tool_duplicates == 0
    assert not any(isinstance(m, AIMessage) for m in context.messages)


def test_unfulfilled_request_is_preserved_as_request_not_as_success():
    """研究被中止时，请求本身仍可解释范围，但不能冒充已经执行的证据。"""
    message = AIMessage(content="", tool_calls=[{"name": "search", "args": {"year": 2025}, "id": "unfulfilled"}])
    data = records(prepare_compression_context([message]))
    assert data == [{"kind": "unfulfilled_tool_request", "tool_name": "search", "arguments": {"year": 2025}}]
