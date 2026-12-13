"""执行 BaseTool，统一并发、超时、结果转换与错误分类。"""

import asyncio
from collections.abc import Mapping
from time import perf_counter

from langchain_core.messages import ToolMessage
from pydantic import ValidationError
from pydantic.v1 import ValidationError as ValidationErrorV1

from .models import ToolErrorCode, ToolResult
from .registry import ToolRegistry


def _valid_tool_call(call: Mapping) -> bool:
    """校验执行器入口结构；工具参数的必填项和类型仍由 BaseTool 校验。"""
    # 先判断 Mapping 再访问字段，将 None 等错误输入转成受控失败。
    return (
        isinstance(call, Mapping)
        and isinstance(call.get("name"), str) and bool(call["name"])
        and isinstance(call.get("id"), str) and bool(call["id"])
        and isinstance(call.get("args"), dict)
    )


class ToolExecutor:
    """在一个工具批次内共享并发槽位，为每次实际执行设置超时。"""

    def __init__(self, registry: ToolRegistry, *, timeout_seconds: float, max_concurrency: int):
        if timeout_seconds <= 0 or max_concurrency < 1:
            raise ValueError("Tool timeout and concurrency must be positive.")
        self.registry = registry
        self.timeout_seconds = timeout_seconds
        self._semaphore = asyncio.Semaphore(max_concurrency)

    async def execute(self, call, config=None) -> ToolResult:
        """普通失败返回 ToolResult；取消继续抛出，让上层清理整个批次。"""
        # elapsed_ms 从排队前开始计时，包含等待槽位与执行耗时。
        started = perf_counter()
        name = call.get("name", "") if isinstance(call, Mapping) else ""
        call_id = call.get("id", "") if isinstance(call, Mapping) else ""

        def result(error=None, content="", artifact=None):
            """在所有出口统一填充调用标识、内容和耗时，避免遗漏关联信息。"""
            return ToolResult(
                tool_name=name if isinstance(name, str) else "",
                tool_call_id=call_id if isinstance(call_id, str) else "",
                content=content, artifact=artifact, error_code=error,
                elapsed_ms=(perf_counter() - started) * 1000,
            )

        if not _valid_tool_call(call):
            return result(ToolErrorCode.INVALID_ARGUMENTS)
        tool = self.registry.get(name)
        # 未知工具必须在调用前转为结果；直接用字典索引会让整个节点抛 KeyError。
        if tool is None:
            return result(ToolErrorCode.UNKNOWN_TOOL)
        try:
            async with self._semaphore:
                # 超时从取得槽位后开始；排队时间不计入单次执行超时。
                # 传完整 tool_call 保留 InjectedToolCallId，config 保留回调等配置。
                # 同步工具由 LangChain 在线程中执行，超时无法强行终止该线程。
                response = await asyncio.wait_for(
                    tool.ainvoke({**call, "type": "tool_call"}, config=config),
                    timeout=self.timeout_seconds,
                )
            if isinstance(response, ToolMessage):
                if response.status == "error":
                    # 工具自行处理过的异常已丢失原始类型，只能统一归为执行失败。
                    return result(ToolErrorCode.EXECUTION_ERROR)
                return result(content=response.content, artifact=response.artifact)
            return result(content=response)
        except (ValidationError, ValidationErrorV1):
            # 兼容新旧 Pydantic Schema，不复制 LangChain 的参数验证实现。
            return result(ToolErrorCode.INVALID_ARGUMENTS)
        except asyncio.TimeoutError:
            return result(ToolErrorCode.TIMEOUT)
        except Exception:
            # 异常原文可能含凭据、URL 和输入参数，只返回安全错误码，不自动重试。
            return result(ToolErrorCode.EXECUTION_ERROR)
