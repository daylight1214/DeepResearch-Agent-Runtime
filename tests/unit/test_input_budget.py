"""输入预算边界：验证调用前拒绝、实际完整请求计数、重试和信息保留。"""

import asyncio
import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import ValidationError

from open_deep_research.configuration import Configuration
from open_deep_research.runtime.context import (
    CompressionInputBudgetError, CompressionIncompleteError, compress_with_budget,
    estimate_input_tokens, prepare_compression_context,
)
from open_deep_research.runtime.context.strategies import _COMPRESSION_INSTRUCTION
from open_deep_research.runtime.context.token_counter import UnsupportedContextContentError
from scripts.benchmark_context_baseline import build_history, load_corpus


def test_compact_keeps_exact_records_and_shortens_wrapper():
    """直接比较同一数据记录，不能仅靠字符变少声称信息保留。"""
    corpus = load_corpus()
    for repetitions in [1, 4]:
        messages = build_history(corpus, repetitions)
        original = [message.model_dump() for message in messages]
        normal = prepare_compression_context(messages, research_topic=corpus["task"])
        compact = prepare_compression_context(messages, research_topic=corpus["task"], format_style="compact")
        def records(result):
            return json.loads(result.messages[0].content.split("只读资料JSON：\n")[1].split("\n\n资料结束。")[0])
        assert records(normal) == records(compact)
        assert estimate_input_tokens(compact.messages) < estimate_input_tokens(normal.messages)
        assert [message.model_dump() for message in messages] == original


def test_counter_includes_unicode_and_call_arguments():
    """中文字节与模型可见调用结构必须计入，不能只统计正文字符。"""
    plain = estimate_input_tokens([HumanMessage(content="abc")])
    assert estimate_input_tokens([HumanMessage(content="汉字文")]) > plain
    assert estimate_input_tokens([AIMessage(content="abc", tool_calls=[
        {"name": "search", "id": "x", "args": {"query": "x" * 200}},
    ])]) > plain + 200


def test_counter_refuses_image_instead_of_claiming_budget_met():
    """多模态不按URL长度虚构Token成本，关闭预算仍可沿用既有回退。"""
    with pytest.raises(UnsupportedContextContentError):
        estimate_input_tokens([HumanMessage(content=[{"type": "image_url", "image_url": {"url": "https://example.org/a"}}])])


def test_exact_boundary_passes_and_system_instruction_is_counted():
    """相等可调用；只少一个估算单位就须在创建模型前拒绝。"""
    messages = [HumanMessage(content="evidence")]
    bound = estimate_input_tokens([SystemMessage(content=_COMPRESSION_INSTRUCTION), *messages])
    calls = []
    class Model:
        async def ainvoke(self, actual):
            calls.append(actual)
            return AIMessage(content="notes")
    result = asyncio.run(compress_with_budget(lambda _: Model(), messages, initial_tokens=16,
        max_tokens=32, source_urls=[], input_token_budget=bound))
    assert result.estimated_input_tokens == bound and result.input_token_budget == bound
    def forbidden(_):
        pytest.fail("超限不能创建模型或发送请求")
    with pytest.raises(CompressionInputBudgetError) as caught:
        asyncio.run(compress_with_budget(forbidden, messages, initial_tokens=16,
            max_tokens=32, source_urls=[], input_token_budget=bound - 1))
    assert caught.value.attempts == 0 and caught.value.reason == "input_budget_exceeded"
    assert isinstance(caught.value, CompressionIncompleteError)
    assert len(calls) == 1


def test_retry_feedback_is_budgeted_before_second_call():
    """首次刚好放得下，不意味着附带重试说明的第二次也能放下。"""
    messages = [HumanMessage(content="PRIVATE_EVIDENCE")]
    original = messages[0].model_dump()
    bound = estimate_input_tokens([SystemMessage(content=_COMPRESSION_INSTRUCTION), *messages])
    calls = []
    class Model:
        async def ainvoke(self, actual):
            calls.append(actual)
            return AIMessage(content="partial", response_metadata={"finish_reason": "length"})
    with pytest.raises(CompressionInputBudgetError) as caught:
        asyncio.run(compress_with_budget(lambda _: Model(), messages, initial_tokens=16,
            max_tokens=32, source_urls=[], input_token_budget=bound))
    assert caught.value.attempts == 1 and len(calls) == 1
    assert "PRIVATE_EVIDENCE" not in str(caught.value)
    assert messages[0].model_dump() == original


@pytest.mark.parametrize("value", [0, -1, True, 1.2, "100"])
def test_direct_budget_rejects_invalid_values(value):
    """公共函数也校验预算，不依赖只有工作流才会经过的Pydantic。"""
    with pytest.raises(ValueError, match="input_token_budget"):
        asyncio.run(compress_with_budget(lambda _: None, [], initial_tokens=16,
            max_tokens=32, source_urls=[], input_token_budget=value))


def test_configuration_environment_and_validation(monkeypatch):
    """配置可被服务读取，非法样式与非正预算在执行前失败。"""
    monkeypatch.setenv("COMPRESSION_CONTEXT_FORMAT", "compact")
    monkeypatch.setenv("COMPRESSION_INPUT_TOKEN_BUDGET", "6000")
    config = Configuration.from_runnable_config()
    assert config.compression_context_format == "compact" and config.compression_input_token_budget == 6000
    for options in [{"compression_context_format": "unknown"}, {"compression_input_token_budget": 0}]:
        with pytest.raises(ValidationError):
            Configuration(**options)
    with pytest.raises(ValueError):
        prepare_compression_context([], format_style="unknown")
