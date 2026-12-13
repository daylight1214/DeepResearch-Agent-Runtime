"""旧导入路径兼容入口，唯一实现在runtime/context/manager.py。

直接导出相同对象，不复制业务代码或增加执行包装；新代码使用runtime.context。
保留已有脚本/使用者的导入，避免目录整理成为破坏性接口变更。
"""

from open_deep_research.runtime.context.manager import (
    CompressionContext,
    prepare_compression_context,
    _CLOSE_RESEARCH,
    _text_content,
)

__all__ = ["CompressionContext", "prepare_compression_context"]
