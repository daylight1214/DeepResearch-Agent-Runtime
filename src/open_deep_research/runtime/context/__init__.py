"""上下文模块的稳定入口；准备资料与压缩执行分别由manager和strategies负责。

实现压缩资料整理及可选的估算输入预算；并非全节点精确Token预算或长期记忆。
业务工作流从本入口导入，协议检测等内部辅助函数留在具体实现模块中。
"""

from .manager import CompressionContext, prepare_compression_context
from .strategies import (
    CompressionIncompleteError,
    CompressionInputBudgetError,
    CompressionModel,
    CompressionResult,
    compress_with_budget,
)
from .token_counter import estimate_input_tokens

__all__ = [
    "CompressionContext", "prepare_compression_context", "CompressionIncompleteError",
    "CompressionModel", "CompressionResult", "compress_with_budget",
    "CompressionInputBudgetError", "estimate_input_tokens",
]
