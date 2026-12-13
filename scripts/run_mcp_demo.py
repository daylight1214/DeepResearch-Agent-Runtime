"""在本机启动真实 MCP HTTP 服务，演示发现、Runtime 调用和短连接清理。"""

import asyncio
import json
import socket
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import uvicorn
from mcp.server.fastmcp import FastMCP
from sse_starlette.sse import AppStatus

from open_deep_research.runtime import ToolRuntime
from open_deep_research.runtime.mcp import MCPManager, MCPServerConfig


@dataclass
class HTTPObservations:
    """记录协议请求与慢工具状态，供演示与真实 HTTP 验收共用。"""

    initializes: int = 0
    deletes: int = 0
    slow_started: asyncio.Event = field(default_factory=asyncio.Event)
    slow_finished: asyncio.Event = field(default_factory=asyncio.Event)
    discovery_started: asyncio.Event = field(default_factory=asyncio.Event)
    discovery_finished: asyncio.Event = field(default_factory=asyncio.Event)


@asynccontextmanager
async def local_mcp_server(discovery_delay: float = 0):
    """绑定系统分配的本地端口并在同一事件循环托管服务，退出时等待 uvicorn 关闭。"""
    # sse-starlette 的进程级退出事件会绑定旧事件循环；本地多轮演示/测试需重建。
    # 服务本身仍按真实 lifespan 启停，此处不替换 HTTP transport 或清理协议。
    AppStatus.should_exit_event = None
    observations = HTTPObservations()
    class LocalFastMCP(FastMCP):
        """保留真实工具发现处理器，仅允许故障注入时延迟响应。"""

        async def list_tools(self):
            """延迟位于服务端 session 生命周期内，便于验证发现取消的资源释放。"""
            if discovery_delay:
                observations.discovery_started.set()
                try:
                    await asyncio.sleep(discovery_delay)
                finally:
                    observations.discovery_finished.set()
            return await super().list_tools()

    mcp = LocalFastMCP("local-demo", json_response=True, stateless_http=False, log_level="CRITICAL")

    @mcp.tool()
    def add(value: int) -> int:
        """将输入整数加一，用于验证真实协议与参数传递。"""
        return value + 1

    @mcp.tool()
    async def fail() -> str:
        """模拟服务端工具执行失败，SDK 将其转换为 isError 结果。"""
        raise RuntimeError("simulated tool failure")

    @mcp.tool()
    async def slow() -> str:
        """模拟可取消的远端操作，用事件证明超时和取消确实触发资源清理。"""
        observations.slow_started.set()
        try:
            await asyncio.sleep(30)
            return "finished"
        finally:
            observations.slow_finished.set()

    app = mcp.streamable_http_app()

    async def observed_app(scope, receive, send):
        """只计数协议方法，不记录正文、请求头或 session 标识。"""
        if scope["type"] != "http":
            await app(scope, receive, send)
            return
        if scope["method"] == "DELETE":
            observations.deletes += 1
        body = bytearray()

        async def observed_receive():
            """旁路观察完整请求体，原消息原样交回 ASGI 服务。"""
            message = await receive()
            if message["type"] == "http.request":
                body.extend(message.get("body", b""))
                if body and not message.get("more_body", False):
                    request = json.loads(body)
                    if isinstance(request, dict) and request.get("method") == "initialize":
                        observations.initializes += 1
            return message

        await app(scope, observed_receive, send)

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.bind(("127.0.0.1", 0))
        listener.listen(128)
        listener.setblocking(False)
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(
            observed_app, host="127.0.0.1", port=port,
            log_config=None, access_log=False, log_level="critical", timeout_graceful_shutdown=2,
        ))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            # 真实启动失败直接抛出；不把等待超时转换成跳过测试。
            async def wait_started():
                """等待 lifespan 完成，避免把启动竞争误判为 MCP 不可用。"""
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("Local MCP server stopped before startup")
                    await asyncio.sleep(0.01)

            await asyncio.wait_for(wait_started(), timeout=5)
            yield f"http://127.0.0.1:{port}/mcp", observations, mcp
        finally:
            server.should_exit = True
            try:
                await asyncio.wait_for(task, timeout=5)
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
    finally:
        listener.close()


async def main():
    """只使用本地服务，不调用模型、真实搜索或外部 API。"""
    async with local_mcp_server() as (url, observed, _):
        manager = MCPManager([MCPServerConfig(name="demo", url=url, tools=["add"])])
        report = await manager.discover()
        if report.has_errors:
            raise RuntimeError("Local MCP discovery failed")
        result = await ToolRuntime(report.tools).execute({
            "name": "demo__add", "args": {"value": 2}, "id": "demo-1",
        })
        print(json.dumps({
            "status": report.statuses[0].status, "tool": result.tool_name,
            "ok": result.ok, "content": result.content,
            "initializes": observed.initializes, "deletes": observed.deletes,
        }, ensure_ascii=False))
        if not result.ok or observed.initializes != 2 or observed.deletes != 2:
            raise RuntimeError("Local MCP acceptance failed")


if __name__ == "__main__":
    asyncio.run(main())
