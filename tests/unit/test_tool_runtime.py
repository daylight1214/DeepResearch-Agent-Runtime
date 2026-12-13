"""Tool Runtime 单元测试：调用真实 BaseTool，但不使用网络和模型。"""

import asyncio
import json
from typing import Annotated

import pytest
from langchain_core.tools import InjectedToolCallId, tool

from open_deep_research.runtime import ToolRuntime
from open_deep_research.runtime.tools import ToolErrorCode, ToolRegistry


@tool
def add(value: int) -> str:
    # 保留作为工具描述的英文 docstring；整数 Schema 用于测试参数校验。
    """Add one to an integer."""
    return str(value + 1)


def call(name="add", args=None, call_id="call-1"):
    """生成模型标准调用字典，让不同用例只需改变待验证的字段。"""
    return {"name": name, "args": {"value": 2} if args is None else args, "id": call_id}


def test_sync_tool_and_message_contract():
    """验证同步工具可执行，且结果内容、状态和调用关联信息保持正确。"""
    result = asyncio.run(ToolRuntime([add]).execute(call()))
    message = result.to_message()
    assert result.ok and result.content == "3"
    assert message.tool_call_id == "call-1" and message.name == "add"
    assert message.status == "success" and result.elapsed_ms >= 0


@pytest.mark.parametrize("invocation,code", [
    (call("missing"), ToolErrorCode.UNKNOWN_TOOL),
    (call(args={"value": "invalid"}), ToolErrorCode.INVALID_ARGUMENTS),
    (call(args={}), ToolErrorCode.INVALID_ARGUMENTS),
    ({"name": "add", "id": "bad", "args": "not a dict"}, ToolErrorCode.INVALID_ARGUMENTS),
    (None, ToolErrorCode.INVALID_ARGUMENTS),
])
def test_invalid_calls_are_classified(invocation, code):
    """逐一验证未知工具、错误类型、缺失参数及非法外层结构的错误码。"""
    result = asyncio.run(ToolRuntime([add]).execute(invocation))
    assert result.error_code == code
    message = result.to_message()
    assert message.status == "error"
    assert json.loads(message.content)["error"]["code"] == code.value


def test_duplicate_and_unsupported_registration():
    """原生工具字典不在本地执行，重复名称或非 BaseTool 对象必须拒绝。"""
    registry = ToolRegistry([add, {"type": "web_search"}])
    assert registry.get("add") is add
    assert registry.get("web_search") is None
    with pytest.raises(ValueError, match="Duplicate"):
        registry.register(add)
    with pytest.raises(TypeError):
        registry.register(object())
    # 注册失败不能破坏已注册对象，原生工具字典也不能变成本地执行入口。
    assert registry.get("add") is add
    assert registry.get("missing") is None


def test_execution_error_is_redacted_and_not_retried():
    """异常归类后不回传敏感测试文本，且工具不会被自动重复执行。"""
    calls = []

    @tool
    async def fail() -> str:
        """Simulate a failing external tool."""
        calls.append(1)
        raise RuntimeError("private credential and raw arguments")

    result = asyncio.run(ToolRuntime([fail]).execute(call("fail", {})))
    assert result.error_code == ToolErrorCode.EXECUTION_ERROR
    assert len(calls) == 1
    assert "private" not in result.to_message().model_dump_json()


def test_config_call_id_and_artifact_are_preserved():
    """验证 RunnableConfig、注入的调用 ID 及 artifact 都经过真实工具传递。"""
    from langchain_core.runnables import RunnableConfig

    @tool(response_format="content_and_artifact")
    async def source(call_id: Annotated[str, InjectedToolCallId], config: RunnableConfig):
        """Return correlated evidence and its artifact."""
        assert config["configurable"]["marker"] == "forwarded"
        return call_id, {"source": "local-fixture"}

    result = asyncio.run(ToolRuntime([source]).execute(
        call("source", {}, "evidence-1"), {"configurable": {"marker": "forwarded"}},
    ))
    assert result.ok and result.content == "evidence-1"
    assert result.to_message().artifact == {"source": "local-fixture"}


def test_timeout_cancels_async_tool_and_releases_slot():
    """慢工具超时后执行 finally，并释放并发槽位，使后续工具仍能成功。"""
    async def scenario():
        cleaned = asyncio.Event()

        @tool
        async def slow() -> str:
            """Wait until cancelled."""
            try:
                await asyncio.sleep(10)
            finally:
                cleaned.set()

        runtime = ToolRuntime([slow, add], timeout_seconds=0.02, max_concurrency=1)
        results = await runtime.execute_many([call("slow", {}), call()])
        assert results[0].error_code == ToolErrorCode.TIMEOUT
        assert cleaned.is_set() and results[1].ok

    asyncio.run(scenario())


def test_concurrency_limit_and_result_order():
    """工具完成顺序可以不同，但峰值并发受限，返回结果仍按提交顺序排列。"""
    async def scenario():
        active = peak = 0

        @tool
        async def work(value: int) -> str:
            """Count concurrent async executions."""
            nonlocal active, peak
            active += 1
            peak = max(active, peak)
            try:
                await asyncio.sleep(0.005 * (4 - value))
                return str(value)
            finally:
                active -= 1

        results = await ToolRuntime([work], max_concurrency=2).execute_many([
            call("work", {"value": i}, str(i)) for i in range(4)
        ])
        assert peak == 2 and active == 0
        assert [r.content for r in results] == ["0", "1", "2", "3"]

    asyncio.run(scenario())


def test_parent_cancellation_cleans_up_all_tasks():
    """取消整批任务时，执行中及排队任务一起退出，不吞掉取消信号。"""
    async def scenario():
        started = asyncio.Event()
        active = 0

        @tool
        async def work() -> str:
            """Wait for cancellation while tracking cleanup."""
            nonlocal active
            active += 1
            started.set()
            try:
                await asyncio.sleep(10)
            finally:
                active -= 1

        runtime = ToolRuntime([work], max_concurrency=1)
        task = asyncio.create_task(runtime.execute_many([call("work", {}), call("work", {})]))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert active == 0

    asyncio.run(scenario())


@pytest.mark.parametrize("settings", [{"max_concurrency": 0}, {"timeout_seconds": 0}])
def test_invalid_settings(settings):
    """非正超时或并发数应在构造 Runtime 时立即失败。"""
    with pytest.raises(ValueError):
        ToolRuntime([add], **settings)
