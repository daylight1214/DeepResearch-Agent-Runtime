"""逐服务发现 MCP 工具，汇总安全状态，并将授权工具交给现有 ToolRuntime。"""

import asyncio
import math
import os
from dataclasses import dataclass, field
from typing import Literal

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient

from .adapter import adapt_tool, await_sdk_call
from .config import MCPServerConfig


@dataclass(frozen=True)
class MCPDiscoveryStatus:
    """保存可公开的发现证据；不保留 URL、headers、异常原文或环境变量值。"""

    server_name: str
    status: Literal["ready", "partial", "error", "disabled", "empty"]
    error_codes: tuple[str, ...] = ()
    available_count: int = 0
    selected_count: int = 0
    unknown_tools: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()


@dataclass
class MCPDiscoveryReport:
    """返回工具及逐服务状态，让调用方区分未授权、空服务和发现失败。"""

    tools: list[BaseTool] = field(default_factory=list)
    statuses: list[MCPDiscoveryStatus] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        """部分成功也保留错误信号，避免把不可用服务误报为全部成功。"""
        return any(status.error_codes for status in self.statuses)


class MCPManager:
    """复用 SDK 短连接，不缓存 session；每次发现返回独立且可调用的工具。"""

    def __init__(self, servers: list[MCPServerConfig], discovery_timeout: float = 10):
        """验证服务名唯一及有限超时，复制配置以免外部后续修改扩大权限。"""
        if not math.isfinite(discovery_timeout) or discovery_timeout <= 0:
            raise ValueError("MCP discovery timeout must be positive and finite")
        names = [server.name for server in servers]
        if len(names) != len(set(names)):
            raise ValueError("Duplicate MCP server name")
        self.servers = [server.model_copy(deep=True) for server in servers]
        self.discovery_timeout = discovery_timeout

    async def discover(self, existing_tool_names: set[str] | None = None) -> MCPDiscoveryReport:
        """逐服务隔离普通失败；取消继续传播，由 SDK 上下文释放当前连接。"""
        report = MCPDiscoveryReport()
        occupied = set(existing_tool_names or ())
        for server in self.servers:
            if not server.enabled or not server.tools:
                report.statuses.append(MCPDiscoveryStatus(
                    server.name, "disabled" if not server.enabled else "empty",
                ))
                continue
            # 缺失环境变量直接拒绝连接，不发送缺认证请求，也不在状态中存变量值。
            headers = {name: os.environ.get(variable, "") for name, variable in server.headers_from_env.items()}
            if any(not value for value in headers.values()):
                report.statuses.append(MCPDiscoveryStatus(server.name, "error", ("missing_env",)))
                continue
            connection = {
                "transport": "streamable_http", "url": server.url,
                "headers": headers, "terminate_on_close": True,
            }
            try:
                # 每个服务单独发现，SDK 内部的初始化/分页/关闭均处于同一超时边界。
                client = MultiServerMCPClient({server.name: connection}, tool_name_prefix=False)
                available = await asyncio.wait_for(
                    await_sdk_call(client.get_tools(server_name=server.name)),
                    timeout=self.discovery_timeout,
                )
            except asyncio.TimeoutError:
                report.statuses.append(MCPDiscoveryStatus(server.name, "error", ("timeout",)))
                continue
            except Exception:
                # 不拼接异常，底层异常可能携带请求 URL 或认证信息。
                report.statuses.append(MCPDiscoveryStatus(server.name, "error", ("unavailable",)))
                continue
            names = {tool.name for tool in available}
            unknown = tuple(name for name in server.tools if name not in names)
            selected = []
            conflicts = []
            for tool in available:
                if tool.name not in server.tools:
                    continue
                adapted = adapt_tool(tool, server.name)
                if adapted.name in occupied:
                    conflicts.append(adapted.name)
                    continue
                occupied.add(adapted.name)
                selected.append(adapted)
            errors = tuple(code for code, present in (
                ("unknown_tools", unknown), ("alias_conflict", conflicts),
            ) if present)
            outcome = ("partial" if selected else "error") if errors else ("ready" if selected else "empty")
            report.tools.extend(selected)
            report.statuses.append(MCPDiscoveryStatus(
                server.name, outcome, errors, len(available), len(selected), unknown, tuple(conflicts),
            ))
        return report
