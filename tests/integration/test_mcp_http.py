"""启动真实本地 FastMCP HTTP 服务，验收 SDK 短连接与 Runtime 的失败边界。"""

import asyncio
import runpy
import socket
from pathlib import Path

import pytest

from open_deep_research.runtime import ToolRuntime
from open_deep_research.runtime.mcp import MCPManager, MCPServerConfig
from open_deep_research.runtime.tools import ToolErrorCode
from open_deep_research.source_policy import source_urls_from_messages


# 演示脚本本身不依赖 tests；测试复用其本地服务，避免两份服务器实现漂移。
local_mcp_server = runpy.run_path(str(Path(__file__).parents[2] / "scripts" / "run_mcp_demo.py"))["local_mcp_server"]


async def assert_sessions_closed(observed, mcp, expected):
    """同时检查线上的 DELETE 和测试服务器实例数；私有字段只用于本地测试观察。"""
    async def wait_closed():
        while mcp.session_manager._server_instances:
            await asyncio.sleep(0.01)
    await asyncio.wait_for(wait_closed(), 3)
    assert observed.initializes == expected and observed.deletes == expected


def test_real_mcp_document_reaches_source_ledger_and_closes_sessions():
    """真实SDK传输后仍能提取来源，防止只在手工字符串消息上通过。"""
    async def scenario():
        async with local_mcp_server() as (url, observed, server):
            def docs() -> str:
                """返回合成资料，不访问外网；这里只验收MCP载荷与来源账本的衔接。"""
                return "--- SOURCE 1: fixture ---\nURL: https://docs.python.org/3/\n\nfixture"
            server.add_tool(docs, name="docs")
            report = await MCPManager([MCPServerConfig(name="research", url=url, tools=["docs"])]).discover()
            assert not report.has_errors
            result = await ToolRuntime(report.tools).execute({"name": "research__docs", "id": "source", "args": {}})
            assert result.ok
            assert source_urls_from_messages([result.to_message()]) == ["https://docs.python.org/3/"]
            await assert_sessions_closed(observed, server, 2)
    asyncio.run(scenario())


def test_real_discovery_and_repeated_runtime_calls_close_sessions():
    """发现后 session 已关；返回的工具仍能反复调用且每次建立独立 session。"""
    async def scenario():
        async with local_mcp_server() as (url, observed, mcp):
            report = await MCPManager([MCPServerConfig(name="local", url=url, tools=["add"])]).discover()
            assert not report.has_errors and len(report.tools) == 1
            await assert_sessions_closed(observed, mcp, 1)
            runtime = ToolRuntime(report.tools)
            for count in [2, 3]:
                result = await runtime.execute({"name": "local__add", "args": {"value": count}, "id": str(count)})
                assert result.ok and "structured_content" in result.artifact
                assert result.artifact["structured_content"]["result"] == count + 1
                await assert_sessions_closed(observed, mcp, count)
    asyncio.run(scenario())


def test_real_iserror_timeout_and_cancellation_release_sessions():
    """服务端错误、Runtime 超时和外部取消均释放 session；取消继续传播。"""
    async def scenario():
        async with local_mcp_server() as (url, observed, mcp):
            report = await MCPManager([MCPServerConfig(name="local", url=url, tools=["fail", "slow", "add"])]).discover()
            runtime = ToolRuntime(report.tools, timeout_seconds=0.4)
            failed = await runtime.execute({"name": "local__fail", "args": {}, "id": "fail"})
            assert failed.error_code == ToolErrorCode.EXECUTION_ERROR
            assert "simulated tool failure" not in str(failed.to_message().content)
            await assert_sessions_closed(observed, mcp, 2)
            timed = await runtime.execute({"name": "local__slow", "args": {}, "id": "timeout"})
            assert timed.error_code == ToolErrorCode.TIMEOUT
            await asyncio.wait_for(observed.slow_finished.wait(), 3)
            await assert_sessions_closed(observed, mcp, 3)
            observed.slow_started.clear()
            observed.slow_finished.clear()
            task = asyncio.create_task(runtime.execute({"name": "local__slow", "args": {}, "id": "cancel"}))
            await asyncio.wait_for(observed.slow_started.wait(), 3)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            await asyncio.wait_for(observed.slow_finished.wait(), 3)
            await assert_sessions_closed(observed, mcp, 4)
            # 失败与取消后仍可创建新 session，证明工具没有绑定已关闭的连接。
            recovered = await runtime.execute({"name": "local__add", "args": {"value": 1}, "id": "after"})
            assert recovered.ok
            await assert_sessions_closed(observed, mcp, 5)
    asyncio.run(scenario())


def test_real_unavailable_service_has_explicit_status():
    """保留一个不监听的本地端口，真实连接拒绝应映射安全状态而非静默空列表。"""
    async def scenario():
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            port = reserved.getsockname()[1]
            report = await MCPManager([MCPServerConfig(
                name="unavailable", url=f"http://127.0.0.1:{port}/mcp", tools=["add"],
            )], discovery_timeout=2).discover()
            assert report.has_errors and not report.tools
            # Windows 连接拒绝也可能先达到总发现预算，两者均明确表示失败。
            assert report.statuses[0].error_codes in [("unavailable",), ("timeout",)]
        async with local_mcp_server() as (url, _, __):
            # 活服务的错误 endpoint 确定性返回 HTTP 404，单独验收 unavailable 分类。
            missing = await MCPManager([MCPServerConfig(
                name="missing", url=url + "/not-found", tools=["add"],
            )]).discover()
            assert missing.statuses[0].error_codes == ("unavailable",)
    asyncio.run(scenario())


@pytest.mark.parametrize("mode", ["timeout", "cancel"])
def test_real_discovery_interruption_closes_session(mode):
    """发现阶段的慢 tools/list 同样受预算与取消约束，且不遗留已初始化连接。"""
    async def scenario():
        async with local_mcp_server(discovery_delay=30) as (url, observed, mcp):
            manager = MCPManager([MCPServerConfig(name="local", url=url, tools=["add"])],
                                 discovery_timeout=0.4 if mode == "timeout" else 10)
            task = asyncio.create_task(manager.discover())
            await asyncio.wait_for(observed.discovery_started.wait(), 3)
            if mode == "cancel":
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                report = await task
                assert report.statuses[0].error_codes == ("timeout",)
            await asyncio.wait_for(observed.discovery_finished.wait(), 3)
            await assert_sessions_closed(observed, mcp, 1)
    asyncio.run(scenario())
