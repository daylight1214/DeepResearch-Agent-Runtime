"""实验处理组校验：旧快照确有旧缺陷，新组走实际修复，避免标签实验。"""

import asyncio
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda

from scripts.benchmark_refinement import load_baseline
from open_deep_research import deep_researcher as current
from open_deep_research.runtime.context import CompressionIncompleteError

# 这些验收依赖未入库的历史源码快照，必须显式选择，不能混入新克隆的日常回归。
pytestmark = pytest.mark.historical


def test_frozen_baseline_accepts_length_but_current_rejects(monkeypatch):
    """同一个截断响应：旧节点当作成功，新节点有限重试后明确失败。"""
    old, _, _ = load_baseline(Path("logs/refinement/baseline_source"))
    model = RunnableLambda(lambda _: AIMessage(content="partial", response_metadata={"finish_reason": "length"}))
    monkeypatch.setattr(old, "configurable_model", model)
    monkeypatch.setattr(current, "configurable_model", model)
    config = {"configurable": {"compression_model_max_tokens": 16, "compression_max_output_tokens": 32,
                                "compression_max_attempts": 2}}
    previous = asyncio.run(old.compress_research({"researcher_messages": [HumanMessage(content="facts")]}, config))
    assert previous["compressed_research"] == "partial"
    with pytest.raises(CompressionIncompleteError):
        asyncio.run(current.compress_research({"researcher_messages": [HumanMessage(content="facts")]}, config))


def test_frozen_writer_ignores_policy_but_current_fails_without_evidence(monkeypatch):
    """两个版本收到相同配置：旧版不检查来源，新版在写作前拒绝无证据报告。"""
    old, _, _ = load_baseline(Path("logs/refinement/baseline_source"))
    model = RunnableLambda(lambda _: AIMessage(content="unsupported https://evil.test/fake", response_metadata={"finish_reason": "stop"}))
    monkeypatch.setattr(old, "configurable_model", model)
    monkeypatch.setattr(current, "configurable_model", model)
    config = {"configurable": {"source_allowed_domains": ["docs.python.org"]}}
    assert asyncio.run(old.final_report_generation({"notes": ["facts"]}, config))["final_report"].startswith("unsupported")
    with pytest.raises(current.ReportValidationError):
        asyncio.run(current.final_report_generation({"notes": ["facts"]}, config))
