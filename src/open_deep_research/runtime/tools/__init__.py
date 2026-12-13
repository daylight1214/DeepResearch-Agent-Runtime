"""导出工具注册表及统一结果协议，供 Runtime 和后续适配器复用。"""

from .models import ToolErrorCode, ToolResult
from .registry import ToolRegistry

__all__ = ["ToolErrorCode", "ToolRegistry", "ToolResult"]
