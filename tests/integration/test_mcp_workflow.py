"""验证多服务配置经原有工具加载入口接入，并保留旧格式兼容分支。"""

import asyncio
from types import SimpleNamespace

import pytest
from langchain_core.tools import ToolException

from open_deep_research import utils
from open_deep_research.runtime.mcp import loader as mcp_loader
from open_deep_research.configuration import Configuration


def test_new_mcp_settings_from_environment(monkeypatch):
    """env JSON 数组解析为强类型配置；认证仍只引用环境变量。"""
    monkeypatch.setenv("MCP_SERVERS", '[{"name":"local","url":"http://127.0.0.1:8765/mcp","tools":["echo"]}]')
    settings = Configuration.from_runnable_config()
    assert settings.mcp_servers[0].name == "local"
    assert settings.mcp_servers[0].tools == ["echo"]


@pytest.mark.parametrize("strict", [False, True])
def test_discovery_policy_reaches_existing_workflow(monkeypatch, strict):
    """可选服务失败可继续；严格模式必须明确失败。"""
    class Manager:
        def __init__(self, servers, **kwargs):
            assert servers[0].name == "fixture"

        async def discover(self, existing_tool_names):
            assert "think_tool" in existing_tool_names
            return SimpleNamespace(tools=[], has_errors=True, statuses=[
                SimpleNamespace(server_name="fixture", status="error", error_codes=("unavailable",)),
            ])

    monkeypatch.setattr(mcp_loader, "MCPManager", Manager)
    config = {"configurable": {"mcp_servers": [{"name": "fixture", "url": "http://127.0.0.1:8765/mcp", "tools": ["echo"]}],
                                "mcp_discovery_strict": strict}}
    if strict:
        with pytest.raises(ToolException, match="MCP discovery failed"):
            asyncio.run(mcp_loader.load_mcp_tools(config, {"think_tool"}))
    else:
        assert asyncio.run(mcp_loader.load_mcp_tools(config, {"think_tool"})) == []


def test_legacy_empty_configuration_remains_optional():
    """没有配置 MCP 时仍可单独运行原有搜索和反思工具。"""
    assert asyncio.run(mcp_loader.load_mcp_tools({}, set())) == []


def test_legacy_single_server_keeps_endpoint_and_plain_names(monkeypatch):
    """旧 root+/mcp 语义和未加前缀的工具名继续兼容。"""
    from langchain_core.tools import tool

    @tool
    async def echo(text: str) -> str:
        """回传测试文本，不调用网络。"""
        return text

    class Client:
        def __init__(self, servers):
            assert servers["server_1"]["url"] == "http://127.0.0.1:8765/mcp"

        async def get_tools(self):
            return [echo]

    monkeypatch.setattr(mcp_loader, "MultiServerMCPClient", Client)
    loaded = asyncio.run(mcp_loader.load_mcp_tools(
        {"configurable": {"mcp_config": {"url": "http://127.0.0.1:8765", "tools": ["echo"]}}}, set(),
    ))
    assert [t.name for t in loaded] == ["echo"]


def test_real_mcp_through_original_tool_loader_and_runtime():
    """真实 HTTP 工具通过 get_all_tools 后仍能在原 Runtime 执行并关闭会话。"""
    from scripts.run_mcp_demo import local_mcp_server
    from open_deep_research.runtime import ToolRuntime

    async def scenario():
        async with local_mcp_server() as (url, observed, server):
            loaded = await utils.get_all_tools({"configurable": {
                "search_api": "none", "mcp_servers": [{"name": "fixture", "url": url, "tools": ["add"]}],
            }})
            result = await ToolRuntime(loaded).execute({"name": "fixture__add", "id": "actual", "args": {"value": 2}})
            assert result.ok
            assert any(block.get("text") == "3" for block in result.content)
            assert observed.initializes == observed.deletes == 2
            assert not server.session_manager._server_instances

    asyncio.run(scenario())
