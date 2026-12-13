"""保存可执行的 LangChain 工具；直接复用工具原有的参数 Schema。"""

from langchain_core.tools import BaseTool


class ToolRegistry:
    """维护当前 Runtime 的“工具名称 → BaseTool”映射，不管理跨请求全局状态。"""

    def __init__(self, tools=()):
        self._tools: dict[str, BaseTool] = {}
        for tool in tools:
            # 字典式原生搜索规格交给模型提供方执行，不是本地可调用的 BaseTool。
            if isinstance(tool, dict):
                continue
            self.register(tool)

    def register(self, tool: BaseTool) -> None:
        """注册 BaseTool；拒绝不支持的对象和重复名称，避免静默覆盖工具。"""
        if not isinstance(tool, BaseTool):
            raise TypeError("Runtime requires LangChain BaseTool instances.")
        if tool.name in self._tools:
            raise ValueError(f"Duplicate tool name: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> BaseTool | None:
        """按名称查询；不存在时返回 None，让执行器生成可处理的错误结果。"""
        return self._tools.get(name)
