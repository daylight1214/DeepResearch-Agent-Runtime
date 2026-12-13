"""给 SDK 工具添加本地命名空间；远端调用仍由原有协程闭包执行。"""

import asyncio
import hashlib
import re
from functools import wraps

from langchain_core.tools import BaseTool


async def await_sdk_call(awaitable):
    """保留外层取消并回收 SDK 子任务，忽略清理时覆盖取消的次生异常。"""
    task = asyncio.create_task(awaitable)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        raise


def tool_alias(server_name: str, remote_name: str) -> str:
    """生成模型可用且不超过 64 字符的稳定别名，特殊名字附摘要避免归一化碰撞。"""
    original = f"{server_name}__{remote_name}"
    normalized = re.sub(r"[^A-Za-z0-9_-]", "_", original)
    if original == normalized and len(original) <= 64:
        return original
    digest = hashlib.sha256(original.encode("utf-8")).hexdigest()[:12]
    return f"{normalized[:50]}__{digest}"


def adapt_tool(tool: BaseTool, server_name: str) -> BaseTool:
    """浅复制 BaseTool 改本地名称，保留 SDK 闭包里的原始远端工具名。"""
    updates = {
        "name": tool_alias(server_name, tool.name),
        "metadata": {**(tool.metadata or {}), "mcp_server": server_name, "mcp_tool": tool.name},
    }
    original = getattr(tool, "coroutine", None)
    if original is not None:
        @wraps(original)
        async def call_with_cancellation_boundary(*args, **kwargs):
            """保留取消语义，避免 SDK 关闭 session 时的次生 HTTP 异常覆盖取消。"""
            # SDK 的任务组在 DELETE 与尚未完成的 POST 竞争时可能抛出异常组。
            # 独立子任务承载 SDK 生命周期；外层先收到取消，再等待子任务完整清理。
            return await await_sdk_call(original(*args, **kwargs))
        updates["coroutine"] = call_with_cancellation_boundary
    return tool.model_copy(update=updates)
