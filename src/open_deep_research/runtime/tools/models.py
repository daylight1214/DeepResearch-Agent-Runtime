"""本地工具与已适配 MCP 工具共用的结果协议及 ToolMessage 转换。"""

import json
from dataclasses import dataclass
from enum import Enum
from typing import Any

from langchain_core.messages import ToolMessage


class ToolErrorCode(str, Enum):
    """用稳定错误码区分失败原因，不依赖异常原文进行判断。"""

    UNKNOWN_TOOL = "unknown_tool"  # 注册表中没有对应名称。
    INVALID_ARGUMENTS = "invalid_arguments"  # 调用结构或参数 Schema 不合法。
    EXECUTION_ERROR = "execution_error"  # 工具自身执行失败。
    TIMEOUT = "timeout"  # 单次执行超时。


@dataclass(frozen=True)
class ToolResult:
    """不可变的单次调用结果；同时承载内容、错误类别和基本执行元数据。"""

    tool_name: str  # 对应模型请求中的 name。
    tool_call_id: str  # 对应请求中的 id，用于把结果关联回正确的工具调用。
    content: Any = ""  # 模型可读取的内容，成功时保留工具原有形态。
    artifact: Any = None  # 供程序使用的附件或结构化证据，保持原样。
    error_code: ToolErrorCode | None = None  # None 表示成功，其余表示分类失败。
    elapsed_ms: float = 0.0  # 包含排队的总耗时，单位为毫秒。

    @property
    def ok(self) -> bool:
        """根据错误码判断成功，避免调用方通过字符串猜测结果状态。"""
        return self.error_code is None

    def to_message(self) -> ToolMessage:
        """转换为原工作流需要的 ToolMessage，保留调用 ID、内容和 artifact。"""
        messages = {
            ToolErrorCode.UNKNOWN_TOOL: "Tool is not registered.",
            ToolErrorCode.INVALID_ARGUMENTS: "Arguments do not match the tool schema.",
            ToolErrorCode.EXECUTION_ERROR: "Tool execution failed.",
            ToolErrorCode.TIMEOUT: "Tool execution exceeded its time limit.",
        }
        # 成功结果不额外包 JSON；只有错误使用固定结构，便于模型及程序识别。
        content = self.content if self.ok else json.dumps({
            "error": {"code": self.error_code.value, "message": messages[self.error_code]},
        })
        return ToolMessage(
            content=content, artifact=self.artifact, name=self.tool_name,
            tool_call_id=self.tool_call_id, status="success" if self.ok else "error",
            additional_kwargs={"runtime": {
                "error_code": self.error_code.value if self.error_code else None,
                "elapsed_ms": self.elapsed_ms,
            }},
        )
