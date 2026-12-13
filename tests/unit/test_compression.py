"""离线验证压缩预算与来源保留契约，不调用外部模型。"""

import asyncio

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from open_deep_research.runtime.context import (
    CompressionIncompleteError,
    compress_with_budget,
)


class FakeFactory:
    """按序输出模型消息并记录真实传入的预算、消息和调用次数。"""

    def __init__(self, outputs):
        """保存固定结果；异常对象由 ainvoke 抛出而非当作正文返回。"""
        self.outputs = iter(outputs)
        self.budgets = []
        self.inputs = []

    def __call__(self, budget):
        """模拟节点每次使用新预算构建 Runnable。"""
        self.budgets.append(budget)
        return self

    async def ainvoke(self, messages):
        """记录输入以验证历史保留和新的紧凑摘要指令。"""
        self.inputs.append(messages)
        result = next(self.outputs)
        if isinstance(result, BaseException):
            raise result
        return result


def run(factory, **kwargs):
    """采用小预算，令测试直接覆盖翻倍与非二次幂上限。"""
    options = dict(initial_tokens=10, max_tokens=35, source_urls=[])
    options.update(kwargs)
    return asyncio.run(compress_with_budget(factory, [HumanMessage(content="研究目标")], **options))


def test_complete_text_without_sources_is_valid():
    """本地工具研究可以没有 URL，完整的首次正文不应触发额外调用。"""
    factory = FakeFactory([AIMessage(content="完整结论", response_metadata={"finish_reason": "stop"})])
    result = run(factory)
    assert result.text == "完整结论"
    assert result.attempts == 1 and result.output_tokens_budget == 10
    assert result.source_urls == () and factory.budgets == [10]
    assert "800 汉字" in factory.inputs[0][0].content


@pytest.mark.parametrize("metadata", [
    {"finish_reason": "length"}, {"finish_reason": "max_tokens"},
    {"stop_reason": "max_tokens"},
])
def test_truncation_retries_with_larger_budget(metadata):
    """存在正文也不能掩盖截断；成功结果不能夹带上一轮半句。"""
    factory = FakeFactory([
        AIMessage(content="不能交付的残缺半句", response_metadata=metadata),
        AIMessage(content="完整结论", response_metadata={"finish_reason": "stop"}),
    ])
    result = run(factory)
    assert result.text == "完整结论" and result.attempts == 2
    assert factory.budgets == [10, 20]
    assert "length" in factory.inputs[1][0].content
    assert "残缺半句" not in str(factory.inputs[1])


def test_ceiling_ends_without_using_partial_text_or_leaking_it():
    """最后一次预算夹到上限；失败诊断不包含模型原文。"""
    factory = FakeFactory([
        AIMessage(content="PRIVATE_RAW", response_metadata={"finish_reason": "length"})
        for _ in range(3)
    ])
    with pytest.raises(CompressionIncompleteError) as caught:
        run(factory, max_tokens=25, max_attempts=10)
    assert factory.budgets == [10, 20, 25]
    assert caught.value.attempts == 3 and caught.value.output_tokens_budget == 25
    assert caught.value.reason == "length" and "PRIVATE_RAW" not in str(caught.value)


def test_attempt_limit_is_independent_from_budget_ceiling():
    """次数先耗尽时不能为了追到预算上限继续请求。"""
    factory = FakeFactory([AIMessage(content="", response_metadata={}) for _ in range(2)])
    with pytest.raises(CompressionIncompleteError) as caught:
        run(factory, max_attempts=2, max_tokens=100)
    assert factory.budgets == [10, 20] and caught.value.reason == "empty_text"


def test_empty_text_is_retried_then_rejected():
    """只有推理块或空白正文不算压缩成功。"""
    factory = FakeFactory([
        AIMessage(content="  "),
        AIMessage(content=[{"type": "reasoning", "reasoning": "只是思考"}]),
    ])
    with pytest.raises(CompressionIncompleteError, match="empty_text"):
        run(factory, max_tokens=20)
    assert factory.budgets == [10, 20]


def test_text_blocks_and_all_source_urls_are_retained():
    """来源保留独立于模型是否重复 URL，清单稳定去重且保留精确地址。"""
    urls = ["https://one.example/a?x=1", "https://two.example/b#part", "https://one.example/a?x=1"]
    factory = FakeFactory([AIMessage(content=[
        {"type": "text", "text": "事实一"},
        {"type": "reasoning", "reasoning": "私有思考"},
        {"type": "text", "text": "事实二"},
    ])])
    result = run(factory, source_urls=urls)
    assert result.source_urls == tuple(urls[:2])
    assert all(url in result.text for url in urls)
    assert result.text.count(urls[0]) == 1
    assert "私有思考" not in result.text and "事实一\n事实二" in result.text
    assert len(urls) == 3  # 不能就地去重调用方持有的来源状态。


@pytest.mark.parametrize("error", [RuntimeError("service failed"), asyncio.CancelledError()])
def test_model_error_and_cancellation_are_not_swallowed(error):
    """非输出完整性问题原样传播，避免错误地当成预算不足反复计费。"""
    factory = FakeFactory([error])
    with pytest.raises(type(error)) as caught:
        run(factory)
    assert caught.value is error and factory.budgets == [10]


def test_messages_are_not_mutated_even_by_model_adapter():
    """拷贝消息列表及内容，防止节点 reducer 重复累积提示或模型修改原状态。"""
    original = [HumanMessage(content=[{"type": "text", "text": "原始事实"}])]
    snapshot = original[0].model_dump()

    class MutatingFactory(FakeFactory):
        """模拟修改输入的适配器，验证对象层面的隔离。"""

        async def ainvoke(self, messages):
            """修改副本嵌套内容后返回正常结果。"""
            messages[1].content[0]["text"] = "已修改"
            messages.append(HumanMessage(content="额外消息"))
            return AIMessage(content="完整结论")

    asyncio.run(compress_with_budget(
        MutatingFactory([]), original, initial_tokens=10, max_tokens=20, source_urls=[],
    ))
    assert len(original) == 1 and original[0].model_dump() == snapshot


@pytest.mark.parametrize("options", [
    {"initial_tokens": 0}, {"max_tokens": -1}, {"max_attempts": 0},
    {"initial_tokens": 40}, {"max_attempts": True},
])
def test_invalid_budget_fails_before_model_call(options):
    """预算配置错误本地失败，保证不会出现无界或零次隐式成功。"""
    factory = FakeFactory([])
    with pytest.raises(ValueError):
        run(factory, **options)
    assert not factory.budgets


DSML = '<｜｜DSML｜｜ calls>\n<｜｜DSML｜｜ invoke name="tool">PRIVATE_RAW</｜｜DSML｜｜ invoke>\n</｜｜DSML｜｜ calls>'


@pytest.mark.parametrize("text", [DSML, "```xml\n" + DSML + "\n```", DSML.replace("｜", "|")])
def test_pure_tool_protocol_retries_at_same_budget_even_at_ceiling(text):
    """stop且非空也不能交付纯调用协议；格式纠正不应盲目提高输出预算。"""
    factory = FakeFactory([AIMessage(content=text, response_metadata={"finish_reason": "stop"}),
                           AIMessage(content="complete notes", response_metadata={"finish_reason": "stop"})])
    result = run(factory, max_tokens=10, max_attempts=2)
    assert result.text == "complete notes" and factory.budgets == [10, 10]


def test_native_tool_calls_fail_with_safe_bounded_diagnostic():
    """原生工具调用同样不是笔记；耗尽次数抛安全错误，不能附URL清单掩盖无正文。"""
    message = AIMessage(content="", tool_calls=[{"name": "tool", "args": {"private": "PRIVATE_RAW"}, "id": "x"}])
    factory = FakeFactory([message, message])
    with pytest.raises(CompressionIncompleteError) as caught:
        run(factory, max_tokens=10, max_attempts=2)
    assert caught.value.reason == "tool_protocol" and caught.value.attempts == 2
    assert "PRIVATE_RAW" not in str(caught.value) and factory.budgets == [10, 10]


def test_protocol_example_with_explanation_remains_valid_notes():
    """研究协议本身可能引用调用块；不能把有解释的正常正文全拒绝。"""
    text = "下面解释协议的调用过程：\n" + DSML + "\n该块只是例子，不会执行。"
    result = run(FakeFactory([AIMessage(content=text)]))
    assert result.text == text and result.attempts == 1
