"""工具组装入口：合并研究结束标记、反思工具、搜索工具和 MCP 工具。

这里只决定有哪些工具，执行、超时和错误协议仍交给 ToolRuntime。"""

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from open_deep_research.configuration import Configuration, SearchAPI
from open_deep_research.state import ResearchComplete
from open_deep_research.runtime.tools.search import get_search_tool
from open_deep_research.runtime.mcp.loader import load_mcp_tools
from open_deep_research.model_utils import get_config_value


@tool(description="Strategic reflection tool for research planning")
def think_tool(reflection: str) -> str:
    """用于反思研究进展并制定决策的工具。

    每次搜索后使用此工具分析结果，并系统地规划下一步。
    这会在研究工作流中设置一个刻意的暂停，以便做出高质量决策。

    使用时机：
    - 收到搜索结果后：我发现了哪些关键信息？
    - 决定下一步之前：现有信息是否足以给出全面回答？
    - 评估研究缺口时：我还缺少哪些具体信息？
    - 结束研究之前：现在能否给出完整回答？

    反思应涵盖：
    1. 当前发现分析 - 我收集到了哪些具体信息？
    2. 缺口评估 - 还有哪些关键信息缺失？
    3. 质量评估 - 是否有足够证据或示例来支持高质量回答？
    4. 策略决策 - 应继续搜索还是直接给出回答？

    Args:
        reflection: 对研究进展、发现、缺口和下一步的详细反思

    Returns:
        确认反思已记录，可用于决策
    """
    return f"Reflection recorded: {reflection}"


async def get_all_tools(config: RunnableConfig):
    """汇集研究、搜索和 MCP 工具，组装完整工具集。

    Args:
        config: 运行时配置，指定搜索 API 和 MCP 设置

    Returns:
        研究操作中所有已配置且可用的工具列表
    """
    # 从核心研究工具开始
    tools = [tool(ResearchComplete), think_tool]

    # 添加已配置的搜索工具
    configurable = Configuration.from_runnable_config(config)
    search_api = SearchAPI(get_config_value(configurable.search_api))
    search_tools = await get_search_tool(search_api)
    tools.extend(search_tools)

    # 记录现有工具名称以避免冲突
    existing_tool_names = {
        tool.name if hasattr(tool, "name") else tool.get("name", "web_search")
        for tool in tools
    }

    # 如果已配置，则添加 MCP 工具
    mcp_tools = await load_mcp_tools(config, existing_tool_names)
    tools.extend(mcp_tools)

    return tools
