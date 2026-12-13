"""上下文模块的稳定入口；准备资料与压缩执行分别由manager和strategies负责。

目前仅实现压缩阶段的上下文整理；输入Token预算器尚未实现，不创建空模块。
业务工作流从本入口导入，协议检测等内部辅助函数留在具体实现模块中。
"""

from .manager import CompressionContext, prepare_compression_context
from .strategies import (
    CompressionIncompleteError,
    CompressionModel,
    CompressionResult,
    compress_with_budget,
)

__all__ = [
    "CompressionContext", "prepare_compression_context", "CompressionIncompleteError",
    "CompressionModel", "CompressionResult", "compress_with_budget",
]
