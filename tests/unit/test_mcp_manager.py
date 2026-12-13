"""用可控 SDK 替身验证权限、状态与命名；不向网络发送任何请求。"""

import asyncio
import json
import re
from dataclasses import asdict

import pytest
from langchain_core.tools import StructuredTool
from pydantic import ValidationError

from open_deep_research.runtime import ToolRuntime
from open_deep_research.runtime.mcp import MCPManager, MCPServerConfig
from open_deep_research.runtime.mcp.adapter import tool_alias
from open_deep_research.runtime.mcp import manager as manager_module


def make_tool(name="add"):
    """闭包返回远端原名，证明本地改名没有改写 SDK 远端调用目标。"""
    async def execute(value: int = 1):
        """模拟远端返回结构化结果。"""
        return f"{name}:{value}"
    return StructuredTool.from_function(
        coroutine=execute, name=name, description="测试工具", metadata={"original": True},
    )


def server(name="first", **kwargs):
    """生成没有凭据的最小服务配置。"""
    return MCPServerConfig(name=name, url="http://localhost:9999/custom", tools=["add"], **kwargs)


def install_client(monkeypatch, behavior):
    """替换 SDK 客户端边界，记录传入连接并控制每个服务的发现行为。"""
    calls = []
    class FakeClient:
        """保持实际 SDK 的 constructor/get_tools 公共接口。"""
        def __init__(self, connections, **kwargs):
            self.connections = connections
            calls.append((connections, kwargs))

        async def get_tools(self, *, server_name):
            return await behavior(server_name)

    monkeypatch.setattr(manager_module, "MultiServerMCPClient", FakeClient)
    return calls


def test_multiserver_permissions_names_and_remote_closure(monkeypatch):
    """同名工具隔离；未授权工具不暴露；复制工具仍调用原始闭包。"""
    original = make_tool()
    async def behavior(name):
        return [original, make_tool("private")]
    calls = install_client(monkeypatch, behavior)
    async def scenario():
        report = await MCPManager([server(), server("second")]).discover()
        assert not report.has_errors
        assert [tool.name for tool in report.tools] == ["first__add", "second__add"]
        assert [status.selected_count for status in report.statuses] == [1, 1]
        assert all(status.available_count == 2 for status in report.statuses)
        for tool in report.tools:
            result = await ToolRuntime([tool]).execute({"name": tool.name, "args": {"value": 3}, "id": "1"})
            assert result.ok and result.content == "add:3"
            assert tool.metadata["mcp_tool"] == "add" and tool.metadata["original"]
        assert original.name == "add" and original.metadata == {"original": True}
        assert calls[0][0]["first"]["url"] == "http://localhost:9999/custom"
    asyncio.run(scenario())


def test_empty_whitelist_and_disabled_do_not_connect(monkeypatch):
    """没有授权与显式禁用都在建立连接前结束。"""
    async def behavior(name):
        raise AssertionError("must not connect")
    calls = install_client(monkeypatch, behavior)
    report = asyncio.run(MCPManager([
        MCPServerConfig(name="empty", url="http://localhost"), server("off", enabled=False),
    ]).discover())
    assert not calls and not report.tools and not report.has_errors
    assert [status.status for status in report.statuses] == ["empty", "disabled"]


def test_status_unknown_conflict_and_partial_success(monkeypatch):
    """未知白名单与本地冲突有独立错误码，且不丢弃同服务的有效工具。"""
    async def behavior(name):
        return [make_tool(), make_tool("other")]
    install_client(monkeypatch, behavior)
    config = MCPServerConfig(name="first", url="http://localhost", tools=["add", "other", "missing"])
    report = asyncio.run(MCPManager([config]).discover({"first__add"}))
    status = report.statuses[0]
    assert report.has_errors and status.status == "partial"
    assert status.error_codes == ("unknown_tools", "alias_conflict")
    assert status.unknown_tools == ("missing",) and status.conflicts == ("first__add",)
    assert [tool.name for tool in report.tools] == ["first__other"]


def test_unavailable_timeout_and_missing_env_are_safe(monkeypatch):
    """单服务失败不阻断后续服务，报告不携带底层异常或凭据。"""
    monkeypatch.delenv("MCP_TEST_ABSENT", raising=False)
    monkeypatch.setenv("MCP_TEST_SECRET", "private-secret")
    async def behavior(name):
        if name == "broken":
            raise RuntimeError("private-secret http://sensitive.example")
        if name == "slow":
            await asyncio.sleep(10)
        return [make_tool()]
    calls = install_client(monkeypatch, behavior)
    report = asyncio.run(MCPManager([
        server("missing", headers_from_env={"Authorization": "MCP_TEST_ABSENT"}),
        server("broken", headers_from_env={"Authorization": "MCP_TEST_SECRET"}),
        server("slow"), server("working"),
    ], discovery_timeout=0.2).discover())
    assert [status.error_codes for status in report.statuses] == [
        ("missing_env",), ("unavailable",), ("timeout",), (),
    ]
    assert report.tools[0].name == "working__add" and len(calls) == 3
    public = json.dumps([asdict(status) for status in report.statuses])
    assert "private-secret" not in public and "sensitive.example" not in public


@pytest.mark.parametrize("cleanup_failure", [False, True])
def test_discovery_cancellation_propagates_and_unwinds(monkeypatch, cleanup_failure):
    """取消不能伪装成 unavailable；发现协程的 finally 必须执行。"""
    async def scenario():
        entered, cleaned = asyncio.Event(), asyncio.Event()
        async def behavior(name):
            entered.set()
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                if cleanup_failure:
                    raise RuntimeError("simulated SDK cleanup error")
                raise
            finally:
                cleaned.set()
        install_client(monkeypatch, behavior)
        task = asyncio.create_task(MCPManager([server()]).discover())
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert cleaned.is_set()
    asyncio.run(scenario())


def test_normalized_alias_collision_is_rejected(monkeypatch):
    """即使远端主动使用摘要别名制造冲突，也不允许第二个工具覆盖第一个。"""
    remote = "has space"
    collision = tool_alias("first", remote).removeprefix("first__")
    async def behavior(name):
        return [make_tool(remote), make_tool(collision)]
    install_client(monkeypatch, behavior)
    report = asyncio.run(MCPManager([MCPServerConfig(
        name="first", url="http://localhost", tools=[remote, collision],
    )]).discover())
    assert len(report.tools) == 1 and report.has_errors
    assert report.statuses[0].error_codes == ("alias_conflict",)


@pytest.mark.parametrize("remote", ["has space", "中文工具", "x" * 200, "slash/tool"])
def test_alias_is_stable_bounded_and_valid(remote):
    """特殊和超长名字附加摘要，避免直接截断导致同名覆盖。"""
    alias = tool_alias("server", remote)
    assert alias == tool_alias("server", remote) and len(alias) <= 64
    assert re.fullmatch(r"[A-Za-z0-9_-]+", alias)
    assert alias != tool_alias("server", remote + "different")


@pytest.mark.parametrize("url", ["file:///tmp/mcp", "https://user:secret@example.com/mcp", "https://example.com/?token=secret", "http://", "http://localhost:bad"])
def test_config_rejects_invalid_or_credential_urls(url):
    """只接受显式 HTTP endpoint；凭据不允许嵌入 URL。"""
    with pytest.raises(ValidationError):
        MCPServerConfig(name="server", url=url)


def test_duplicate_names_bad_headers_and_timeout():
    """配置错误在连接前暴露，不到运行阶段才出现覆盖。"""
    with pytest.raises(ValueError, match="Duplicate"):
        MCPManager([server(), server()])
    for timeout in [0, -1, float("nan"), float("inf")]:
        with pytest.raises(ValueError):
            MCPManager([], discovery_timeout=timeout)
    with pytest.raises(ValidationError):
        server(headers_from_env={"Authorization": "Bearer secret"})
    with pytest.raises(ValidationError):
        server(headers_from_env={"Bad\nHeader": "ENV"})
