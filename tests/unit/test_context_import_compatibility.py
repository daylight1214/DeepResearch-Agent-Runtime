"""目录归位的接口验收：旧入口保留对象身份、异常捕获和历史数据反序列化。"""

import asyncio
import importlib.util
import pickle
import sys
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from open_deep_research import compression as old_compression
from open_deep_research import compression_context as old_context
from open_deep_research.runtime import context
from open_deep_research.runtime.context import strategies


def test_old_imports_are_aliases_and_catch_new_errors():
    """兼容层不能重新定义类型，否则旧调用方可能接不到新模块抛出的异常。"""
    assert old_context.CompressionContext is context.CompressionContext
    assert old_context.prepare_compression_context is context.prepare_compression_context
    assert old_compression.CompressionResult is context.CompressionResult
    assert old_compression.compress_with_budget is context.compress_with_budget
    assert old_compression._is_tool_protocol_output is strategies._is_tool_protocol_output

    class Model:
        async def ainvoke(self, messages):
            return AIMessage(content="", tool_calls=[{"name": "tool", "args": {}, "id": "x"}])

    with pytest.raises(old_compression.CompressionIncompleteError) as caught:
        asyncio.run(context.compress_with_budget(
            lambda budget: Model(), [HumanMessage(content="task")],
            initial_tokens=10, max_tokens=10, max_attempts=1, source_urls=[],
        ))
    assert type(caught.value) is context.CompressionIncompleteError
    assert caught.value.reason == "tool_protocol"


def test_actual_legacy_result_pickle_loads_through_compatibility_import(monkeypatch):
    """用真实旧源码生成旧模块路径pickle，再由兼容入口读取；不是历史checkpoint全量迁移测试。"""
    fixture = Path(__file__).resolve().parents[1] / "fixtures/compression_context/baseline/src/open_deep_research/compression.py"
    name = "open_deep_research.compression"
    spec = importlib.util.spec_from_file_location(name, fixture)
    legacy = importlib.util.module_from_spec(spec)
    # 临时注册旧模块供dataclass/pickle解析，退出上下文立即恢复，不污染后续图测试。
    with monkeypatch.context() as temporary:
        temporary.setitem(sys.modules, name, legacy)
        spec.loader.exec_module(legacy)
        original = legacy.CompressionResult("notes", 1, 3072, ("https://example.org/a",))
        saved = pickle.dumps(original)
    restored = pickle.loads(saved)
    assert type(restored) is context.CompressionResult
    assert restored == context.CompressionResult("notes", 1, 3072, ("https://example.org/a",))
