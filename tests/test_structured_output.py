"""结构化输出回归测试：覆盖工具调用缺失、空结果及节点路由。"""

import asyncio
import json

import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from langgraph.graph import END

from open_deep_research.state import ClarifyWithUser, ResearchQuestion, Summary
from open_deep_research.structured_output import with_validated_structured_output


class StubModel:
    """按预设顺序返回结果或抛异常，精确检查重试次数，不调用真实模型。"""
    def __init__(self, *responses):
        self.responses = responses
        self.calls = 0

    def with_structured_output(self, schema, *, include_raw):
        assert include_raw is True

        def respond(_):
            response = self.responses[min(self.calls, len(self.responses) - 1)]
            self.calls += 1
            if isinstance(response, Exception):
                raise response
            return response

        return RunnableLambda(respond)


def raw_response(content="", **kwargs):
    """模拟 include_raw=True 的返回格式：有原始消息，但没有解析对象。"""
    return {"raw": AIMessage(content=content, **kwargs), "parsed": None,
            "parsing_error": None}


@pytest.mark.parametrize("schema,values", [
    (ClarifyWithUser, {"need_clarification": True, "question": "研究什么？", "verification": ""}),
    (ResearchQuestion, {"research_brief": "研究工具调用的错误处理"}),
    (Summary, {"summary": "主要发现", "key_excerpts": "相关证据"}),
])
def test_valid_tool_result(schema, values):
    """合法结构化对象应直接返回，不应触发额外的模型调用。"""
    expected = schema(**values)
    model = StubModel({"parsed": expected, "raw": AIMessage(content="")})
    result = with_validated_structured_output(model, schema, max_attempts=1).invoke([])
    assert result == expected
    assert model.calls == 1


@pytest.mark.parametrize("content", [
    '{"research_brief":"validated text"}',
    '```json\n{"research_brief":"validated text"}\n```',
    [{"type": "text", "text": '{"research_brief":"validated text"}'}],
])
def test_json_text_without_tool_call(content):
    """正文、Markdown 代码块及文本块中的合法 JSON 均可作为兼容回退。"""
    model = StubModel(raw_response(content))
    result = with_validated_structured_output(model, ResearchQuestion, max_attempts=1).invoke([])
    assert result.research_brief == "validated text"


@pytest.mark.parametrize("failure", [
    raw_response(),
    raw_response("not JSON"),
    raw_response('{"research_brief":"truncated"'),
    raw_response('{"wrong_field":"missing required field"}'),
    {"parsed": {"wrong_field": "invalid parsed object"}},
    RuntimeError("temporary model failure"),
])
def test_failures_retry_entire_invocation(failure):
    """空结果、非法格式、缺字段或模型异常必须重试整个调用，而非只重解析。"""
    model = StubModel(failure, raw_response('{"research_brief":"recovered"}'))
    result = with_validated_structured_output(model, ResearchQuestion, max_attempts=2).invoke([])
    assert result.research_brief == "recovered"
    assert model.calls == 2


def test_retry_exhaustion_is_explicit_and_does_not_expose_raw_text():
    """重试耗尽后抛明确解析异常，且异常消息不包含原始模型文本。"""
    model = StubModel(raw_response("private invalid response"))
    with pytest.raises(OutputParserException, match="ResearchQuestion") as error:
        with_validated_structured_output(model, ResearchQuestion, max_attempts=2).invoke([])
    assert model.calls == 2
    assert "private invalid response" not in str(error.value)


def test_reasoning_is_not_used_as_final_output():
    """即使 reasoning 中存在类似 JSON 的文本，也不能冒充最终结构化答案。"""
    model = StubModel(raw_response(additional_kwargs={
        "reasoning_content": '{"research_brief":"internal reasoning"}',
    }))
    with pytest.raises(OutputParserException):
        with_validated_structured_output(model, ResearchQuestion, max_attempts=1).invoke([])


@pytest.mark.parametrize("needs_clarification", [True, False])
def test_clarification_node_routes_json_text_without_tool_call(monkeypatch, needs_clarification):
    """先返回空结果再返回正文 JSON，验证澄清节点两条路由都能正确执行。"""
    from open_deep_research import deep_researcher

    model = StubModel(raw_response(), raw_response(json.dumps({
        "need_clarification": needs_clarification,
        "question": "你想研究什么主题？",
        "verification": "开始研究。",
    }, ensure_ascii=False)))
    monkeypatch.setattr(deep_researcher, "configurable_model", model)
    command = asyncio.run(deep_researcher.clarify_with_user(
        {"messages": [HumanMessage(content="你是谁")]},
        {"configurable": {"max_structured_output_retries": 2}},
    ))
    assert model.calls == 2
    assert command.goto == (END if needs_clarification else "write_research_brief")
    assert command.update["messages"][0].content == (
        "你想研究什么主题？" if needs_clarification else "开始研究。"
    )
