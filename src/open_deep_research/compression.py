"""旧导入路径兼容入口，唯一实现在runtime/context/strategies.py。

类、异常与函数直接指向同一对象，保持旧异常捕获和数据类型引用兼容。
历史脚本使用过的内部辅助名称也保留导出；新业务代码使用runtime.context。
"""

from open_deep_research.runtime.context.strategies import (
    CompressionIncompleteError,
    CompressionModel,
    CompressionResult,
    compress_with_budget,
    _COMPRESSION_INSTRUCTION,
    _is_tool_protocol_output,
    _response_text,
)

__all__ = ["CompressionIncompleteError", "CompressionModel", "CompressionResult", "compress_with_budget"]
