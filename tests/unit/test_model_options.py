"""验证 DeepSeek 专用请求参数的隔离以及空报告不能冒充成功。"""

import asyncio

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from open_deep_research.model_options import model_options


@pytest.mark.parametrize("enabled,expected", [(False, "disabled"), (True, "enabled")])
def test_deepseek_mode(enabled, expected):
    """开关必须反映到真实请求使用的 extra_body 字段。"""
    assert model_options("deepseek:deepseek-flash", enabled) == {"extra_body": {"thinking": {"type": expected}}}


def test_other_providers_unchanged():
    """DeepSeek 专用字段不能发送给其他提供方。"""
    assert model_options("anthropic:some-model", False) == {}


def test_empty_report_is_explicit_failure(monkeypatch):
    """模拟空正文；保留原节点错误协议，但不能静默返回空报告。"""
    from open_deep_research import deep_researcher
    monkeypatch.setattr(deep_researcher, "configurable_model", RunnableLambda(lambda _: AIMessage(content="")))
    result = asyncio.run(deep_researcher.final_report_generation({"notes": ["fixture"]}, {}))
    assert result["final_report"].startswith("Error generating final report")
