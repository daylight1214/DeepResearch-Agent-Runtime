"""工作流 MCP 加载入口：选择新多服务配置或兼容旧单服务配置。

新配置交给 MCPManager 发现和授权，认证包装由 auth 提供。"""

import logging
import warnings
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, ToolException, tool
from langchain_mcp_adapters.client import MultiServerMCPClient
from open_deep_research.configuration import Configuration
from open_deep_research.runtime.mcp.manager import MCPManager
from open_deep_research.runtime.mcp.auth import fetch_tokens, wrap_mcp_authenticate_tool


async def load_mcp_tools(
    config: RunnableConfig,
    existing_tool_names: set[str],
) -> list[BaseTool]:
    """加载并配置带有身份验证功能的 MCP（Model Context Protocol）工具。

    Args:
        config: 运行时配置，包含 MCP 服务器详情
        existing_tool_names: 已在使用的工具名称集合，用于避免冲突

    Returns:
        已配置且可供使用的 MCP 工具列表
    """
    configurable = Configuration.from_runnable_config(config)

    # 新格式走多服务管理器；旧 mcp_config 分支保留旧名称和 root+/mcp 语义。
    # SDK 工具每次调用自建短会话，不能把绑定已关闭发现会话的工具返回给 Runtime。
    if configurable.mcp_servers:
        manager = MCPManager(
            configurable.mcp_servers,
            discovery_timeout=configurable.mcp_discovery_timeout_seconds,
        )
        report = await manager.discover(existing_tool_names=existing_tool_names)
        for status in report.statuses:
            if status.error_codes:
                # 只记服务标识和错误码，不输出 URL、headers 或服务端异常原文。
                logging.warning("MCP discovery server=%s status=%s codes=%s",
                                status.server_name, status.status, status.error_codes)
        if configurable.mcp_discovery_strict and report.has_errors:
            raise ToolException("MCP discovery failed; inspect safe discovery status codes")
        return [wrap_mcp_authenticate_tool(tool) for tool in report.tools]

    # 步骤 1：如有需要，处理身份验证
    if configurable.mcp_config and configurable.mcp_config.auth_required:
        mcp_tokens = await fetch_tokens(config)
    else:
        mcp_tokens = None

    # 步骤 2：验证配置要求
    config_valid = (
        configurable.mcp_config and
        configurable.mcp_config.url and
        configurable.mcp_config.tools and
        (mcp_tokens or not configurable.mcp_config.auth_required)
    )

    if not config_valid:
        return []

    # 步骤 3：建立 MCP 服务器连接
    server_url = configurable.mcp_config.url.rstrip("/") + "/mcp"

    # 如果有可用令牌，则配置身份验证标头
    auth_headers = None
    if mcp_tokens:
        auth_headers = {"Authorization": f"Bearer {mcp_tokens['access_token']}"}

    mcp_server_config = {
        "server_1": {
            "url": server_url,
            "headers": auth_headers,
            "transport": "streamable_http"
        }
    }
    # TODO：OAP 合并 Multi-MCP Server 支持后，更新此代码

    # 步骤 4：从 MCP 服务器加载工具
    try:
        client = MultiServerMCPClient(mcp_server_config)
        available_mcp_tools = await client.get_tools()
    except Exception:
        # 如果连接 MCP 服务器失败，则返回空列表
        return []

    # 步骤 5：筛选并配置工具
    configured_tools = []
    for mcp_tool in available_mcp_tools:
        # 跳过名称冲突的工具
        if mcp_tool.name in existing_tool_names:
            warnings.warn(
                f"MCP tool '{mcp_tool.name}' conflicts with existing tool name - skipping"
            )
            continue

        # 仅包含配置中指定的工具
        if mcp_tool.name not in set(configurable.mcp_config.tools):
            continue

        # 为工具添加身份验证处理并将其加入列表
        enhanced_tool = wrap_mcp_authenticate_tool(mcp_tool)
        configured_tools.append(enhanced_tool)

    return configured_tools
