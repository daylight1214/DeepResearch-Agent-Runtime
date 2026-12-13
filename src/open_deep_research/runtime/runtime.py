"""工作流使用的工具执行入口：组合注册表、执行器与批次取消管理。"""

import asyncio

from .tools.executor import ToolExecutor
from .tools.registry import ToolRegistry


class ToolRuntime:
    """复用现有 BaseTool，统一执行策略；一个实例对应一个工具批次的并发边界。"""

    def __init__(self, tools=(), *, timeout_seconds=60.0, max_concurrency=5):
        # 注册表负责“能调用什么”，执行器负责“如何执行”，工作流不依赖内部细节。
        self.registry = ToolRegistry(tools)
        self.executor = ToolExecutor(
            self.registry, timeout_seconds=timeout_seconds,
            max_concurrency=max_concurrency,
        )

    async def execute(self, call, config=None):
        """接收含 name、id、args 的模型调用，返回成功或失败的 ToolResult。"""
        return await self.executor.execute(call, config)

    async def execute_many(self, calls, config=None):
        """并行处理一批调用，按提交顺序返回结果；取消时等待所有任务清理。"""
        # 任务可以先创建；实际进入工具的数量由共享 Semaphore 限制。
        tasks = [asyncio.create_task(self.execute(call, config)) for call in calls]
        try:
            # gather 按输入顺序收集，避免不同耗时导致工具结果与调用 ID 错配。
            return await asyncio.gather(*tasks)
        except BaseException:
            # CancelledError 也必须传播；gather 失败后不能留下无人管理的兄弟任务。
            for task in tasks:
                task.cancel()
            # 等待 finally 等清理逻辑结束；清理中的异常不覆盖最初的异常。
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
