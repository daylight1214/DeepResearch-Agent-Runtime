from typing import List, Annotated, TypedDict, Literal, cast
from pydantic import BaseModel, Field
import operator
import warnings

from langchain.chat_models import init_chat_model
from langchain_core.tools import tool, BaseTool
from langchain_core.runnables import RunnableConfig
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.graph import MessagesState

from langgraph.types import Command, Send
from langgraph.graph import START, END, StateGraph

from legacy.configuration import MultiAgentConfiguration
from legacy.utils import (
    get_config_value,
    tavily_search,
    duckduckgo_search,
    get_today_str,
)

from legacy.prompts import SUPERVISOR_INSTRUCTIONS, RESEARCH_INSTRUCTIONS

## 工具工厂 - 将根据配置进行初始化
def get_search_tool(config: RunnableConfig):
    """根据配置获取相应的搜索工具。"""
    configurable = MultiAgentConfiguration.from_runnable_config(config)
    search_api = get_config_value(configurable.search_api)

    # 未请求搜索工具时返回 None
    if search_api.lower() == "none":
        return None

    # TODO：将其他搜索功能配置为工具
    if search_api.lower() == "tavily":
        search_tool = tavily_search
    elif search_api.lower() == "duckduckgo":
        search_tool = duckduckgo_search
    else:
        raise NotImplementedError(
            f"The search API '{search_api}' is not yet supported in the multi-agent implementation. "
            f"Currently, only Tavily/DuckDuckGo/None is supported. Please use the graph-based implementation in "
            f"src/open_deep_research/graph.py for other search APIs, or set search_api to 'tavily', 'duckduckgo', or 'none'."
        )

    tool_metadata = {**(search_tool.metadata or {}), "type": "search"}
    search_tool.metadata = tool_metadata
    return search_tool

class Section(BaseModel):
    """报告章节。"""
    name: str = Field(
        description="Name for this section of the report.",
    )
    description: str = Field(
        description="Research scope for this section of the report.",
    )
    content: str = Field(
        description="The content of the section."
    )

class Sections(BaseModel):
    """报告章节标题列表。"""
    sections: List[str] = Field(
        description="Sections of the report.",
    )

class Introduction(BaseModel):
    """报告引言。"""
    name: str = Field(
        description="Name for the report.",
    )
    content: str = Field(
        description="The content of the introduction, giving an overview of the report."
    )

class Conclusion(BaseModel):
    """报告结论。"""
    name: str = Field(
        description="Name for the conclusion of the report.",
    )
    content: str = Field(
        description="The content of the conclusion, summarizing the report."
    )

class Question(BaseModel):
    """提出后续问题以澄清报告范围。"""
    question: str = Field(
        description="A specific question to ask the user to clarify the scope, focus, or requirements of the report."
    )

# 用于指示研究已完成的空操作工具
class FinishResearch(BaseModel):
    """结束研究。"""

# 用于指示报告撰写已完成的空操作工具
class FinishReport(BaseModel):
    """结束报告撰写。"""

## 状态
class ReportStateOutput(MessagesState):
    final_report: str # 最终报告
    # 仅用于评估
    # 仅当 configurable.include_source_str 为 True 时才包含
    source_str: str # 格式化后的网络搜索来源内容

class ReportState(MessagesState):
    sections: list[str] # 报告章节列表
    completed_sections: Annotated[list[Section], operator.add] # Send() API 键
    final_report: str # 最终报告
    # 仅用于评估
    # 仅当 configurable.include_source_str 为 True 时才包含
    source_str: Annotated[str, operator.add] # 格式化后的网络搜索来源内容

class SectionState(MessagesState):
    section: str # 报告章节
    completed_sections: list[Section] # 为 Send() API 在外层状态中复制的最终键
    # 仅用于评估
    # 仅当 configurable.include_source_str 为 True 时才包含
    source_str: str # 格式化后的网络搜索来源内容

class SectionOutputState(TypedDict):
    completed_sections: list[Section] # 为 Send() API 在外层状态中复制的最终键
    # 仅用于评估
    # 仅当 configurable.include_source_str 为 True 时才包含
    source_str: str # 格式化后的网络搜索来源内容


async def _load_mcp_tools(
    config: RunnableConfig,
    existing_tool_names: set[str],
) -> list[BaseTool]:
    configurable = MultiAgentConfiguration.from_runnable_config(config)
    if not configurable.mcp_server_config:
        return []

    mcp_server_config = configurable.mcp_server_config
    client = MultiServerMCPClient(mcp_server_config)
    mcp_tools = await client.get_tools()
    filtered_mcp_tools: list[BaseTool] = []
    for tool in mcp_tools:
        # TODO：这可能很难管理
        # 尤其是在开发者无法控制的远程服务器上
        # 最佳方案是在 MultiServerMCPClient 中允许使用工具名称前缀
        if tool.name in existing_tool_names:
            warnings.warn(
                f"Trying to add MCP tool with a name {tool.name} that is already in use - this tool will be ignored."
            )
            continue

        if configurable.mcp_tools_to_include and tool.name not in configurable.mcp_tools_to_include:
            continue

        filtered_mcp_tools.append(tool)

    return filtered_mcp_tools


# 工具列表将根据配置动态构建
async def get_supervisor_tools(config: RunnableConfig) -> list[BaseTool]:
    """根据配置获取监督器工具。"""
    configurable = MultiAgentConfiguration.from_runnable_config(config)
    search_tool = get_search_tool(config)
    tools = [tool(Sections), tool(Introduction), tool(Conclusion), tool(FinishReport)]
    if configurable.ask_for_clarification:
        tools.append(tool(Question))
    if search_tool is not None:
        tools.append(search_tool)  # 如果有可用的搜索工具，则添加
    existing_tool_names = {cast(BaseTool, tool).name for tool in tools}
    mcp_tools = await _load_mcp_tools(config, existing_tool_names)
    tools.extend(mcp_tools)
    return tools


async def get_research_tools(config: RunnableConfig) -> list[BaseTool]:
    """根据配置获取研究工具。"""
    search_tool = get_search_tool(config)
    tools = [tool(Section), tool(FinishResearch)]
    if search_tool is not None:
        tools.append(search_tool)  # 如果有可用的搜索工具，则添加
    existing_tool_names = {cast(BaseTool, tool).name for tool in tools}
    mcp_tools = await _load_mcp_tools(config, existing_tool_names)
    tools.extend(mcp_tools)
    return tools


async def supervisor(state: ReportState, config: RunnableConfig):
    """由 LLM 决定是否调用工具。"""

    # 消息
    messages = state["messages"]

    # 获取配置
    configurable = MultiAgentConfiguration.from_runnable_config(config)
    supervisor_model = get_config_value(configurable.supervisor_model)

    # 初始化模型
    llm = init_chat_model(model=supervisor_model)
    
    # 如果章节已完成但最终报告尚未生成，则开始撰写引言和结论
    if state.get("completed_sections") and not state.get("final_report"):
        research_complete_message = {"role": "user", "content": "Research is complete. Now write the introduction and conclusion for the report. Here are the completed main body sections: \n\n" + "\n\n".join([s.content for s in state["completed_sections"]])}
        messages = messages + [research_complete_message]

    # 根据配置获取工具
    supervisor_tool_list = await get_supervisor_tools(config)
    
    
    llm_with_tools = (
        llm
        .bind_tools(
            supervisor_tool_list,
            parallel_tool_calls=False,
            # 强制至少调用一次工具
            tool_choice="any"
        )
    )

    # 获取系统提示
    system_prompt = SUPERVISOR_INSTRUCTIONS.format(today=get_today_str())
    if configurable.mcp_prompt:
        system_prompt += f"\n\n{configurable.mcp_prompt}"

    # 调用
    return {
        "messages": [
            await llm_with_tools.ainvoke(
                [
                    {
                        "role": "system",
                        "content": system_prompt
                    }
                ]
                + messages
            )
        ]
    }

async def supervisor_tools(state: ReportState, config: RunnableConfig)  -> Command[Literal["supervisor", "research_team", "__end__"]]:
    """执行工具调用，并将结果发送给研究智能体。"""
    configurable = MultiAgentConfiguration.from_runnable_config(config)

    result = []
    sections_list = []
    intro_content = None
    conclusion_content = None
    source_str = ""

    # 根据配置获取工具
    supervisor_tool_list = await get_supervisor_tools(config)
    supervisor_tools_by_name = {tool.name: tool for tool in supervisor_tool_list}
    search_tool_names = {
        tool.name
        for tool in supervisor_tool_list
        if tool.metadata is not None and tool.metadata.get("type") == "search"
    }

    # 首先处理所有工具调用，确保逐一响应（OpenAI 要求）
    for tool_call in state["messages"][-1].tool_calls:
        # 获取工具
        tool = supervisor_tools_by_name[tool_call["name"]]
        # 执行工具调用 - 异步工具使用 ainvoke
        try:
            observation = await tool.ainvoke(tool_call["args"], config)
        except NotImplementedError:
            observation = tool.invoke(tool_call["args"], config)

        # 追加到消息
        result.append({"role": "tool", 
                       "content": observation, 
                       "name": tool_call["name"], 
                       "tool_call_id": tool_call["id"]})
        
        # 保存特殊工具结果，以便在所有工具调用完成后处理
        if tool_call["name"] == "Question":
            # 已调用问题工具 - 返回监督器以提出问题
            question_obj = cast(Question, observation)
            result.append({"role": "assistant", "content": question_obj.question})
            return Command(goto=END, update={"messages": result})
        elif tool_call["name"] == "FinishReport":
            result.append({"role": "user", "content": "Report is Finish"})
            return Command(goto=END, update={"messages": result})
        elif tool_call["name"] == "Sections":
            sections_list = cast(Sections, observation).sections
        elif tool_call["name"] == "Introduction":
            # 若引言尚未格式化，则为其添加正确的 H1 标题
            observation = cast(Introduction, observation)
            if not observation.content.startswith("# "):
                intro_content = f"# {observation.name}\n\n{observation.content}"
            else:
                intro_content = observation.content
        elif tool_call["name"] == "Conclusion":
            # 若结论尚未格式化，则为其添加正确的 H2 标题
            observation = cast(Conclusion, observation)
            if not observation.content.startswith("## "):
                conclusion_content = f"## {observation.name}\n\n{observation.content}"
            else:
                conclusion_content = observation.content
        elif tool_call["name"] in search_tool_names and configurable.include_source_str:
            source_str += cast(str, observation)

    # 处理完所有工具调用后，决定下一步操作
    if sections_list:
        # 将章节发送给研究智能体
        return Command(goto=[Send("research_team", {"section": s}) for s in sections_list], update={"messages": result})
    elif intro_content:
        # 等待结论时暂存引言
        # 在消息中追加指引，让 LLM 接下来撰写结论
        result.append({"role": "user", "content": "Introduction written. Now write a conclusion section."})
        state_update = {
            "final_report": intro_content,
            "messages": result,
        }
    elif conclusion_content:
        # 获取所有章节并按正确顺序合并：引言、正文各章、结论
        intro = state.get("final_report", "")
        body_sections = "\n\n".join([s.content for s in state["completed_sections"]])
        
        # 按正确顺序汇编最终报告
        complete_report = f"{intro}\n\n{body_sections}\n\n{conclusion_content}"
        
        # 在消息中追加内容以指示任务完成
        result.append({"role": "user", "content": "Report is now complete with introduction, body sections, and conclusion."})

        state_update = {
            "final_report": complete_report,
            "messages": result,
        }
    else:
        # 默认情况（例如搜索工具）
        state_update = {"messages": result}

    # 为评估包含来源字符串
    if configurable.include_source_str and source_str:
        state_update["source_str"] = source_str

    return Command(goto="supervisor", update=state_update)

async def supervisor_should_continue(state: ReportState) -> str:
    """根据 LLM 是否调用工具，决定继续循环还是停止。"""

    messages = state["messages"]
    last_message = messages[-1]
    # 监督器提出了问题或已完成，因此结束
    if not last_message.tool_calls:
        # 退出图
        return END

    # 如果 LLM 调用了工具，则执行相应操作
    return "supervisor_tools"

async def research_agent(state: SectionState, config: RunnableConfig):
    """由 LLM 决定是否调用工具。"""
    
    # 获取配置
    configurable = MultiAgentConfiguration.from_runnable_config(config)
    researcher_model = get_config_value(configurable.researcher_model)
    
    # 初始化模型
    llm = init_chat_model(model=researcher_model)

    # 根据配置获取工具
    research_tool_list = await get_research_tools(config)
    system_prompt = RESEARCH_INSTRUCTIONS.format(
        section_description=state["section"],
        number_of_queries=configurable.number_of_queries,
        today=get_today_str(),
    )
    if configurable.mcp_prompt:
        system_prompt += f"\n\n{configurable.mcp_prompt}"

    # 确保至少有一条用户消息（Anthropic 要求）
    messages = state.get("messages", [])
    if not messages:
        messages = [{"role": "user", "content": f"Please research and write the section: {state['section']}"}]

    return {
        "messages": [
            # 强制调用工具，以继续搜索或调用 Section 工具撰写章节
            await llm.bind_tools(research_tool_list,             
                                 parallel_tool_calls=False,
                                 # 强制至少调用一次工具
                                 tool_choice="any").ainvoke(
                [
                    {
                        "role": "system",
                        "content": system_prompt
                    }
                ]
                + messages
            )
        ]
    }

async def research_agent_tools(state: SectionState, config: RunnableConfig):
    """执行工具调用，并将流程路由至监督器或继续研究循环。"""
    configurable = MultiAgentConfiguration.from_runnable_config(config)

    result = []
    completed_section = None
    source_str = ""
    
    # 根据配置获取工具
    research_tool_list = await get_research_tools(config)
    research_tools_by_name = {tool.name: tool for tool in research_tool_list}
    search_tool_names = {
        tool.name
        for tool in research_tool_list
        if tool.metadata is not None and tool.metadata.get("type") == "search"
    }
    
    # 首先处理所有工具调用（OpenAI 要求）
    for tool_call in state["messages"][-1].tool_calls:
        # 获取工具
        tool = research_tools_by_name[tool_call["name"]]
        # 执行工具调用 - 异步工具使用 ainvoke
        try:
            observation = await tool.ainvoke(tool_call["args"], config)
        except NotImplementedError:
            observation = tool.invoke(tool_call["args"], config)

        # 追加到消息
        result.append({"role": "tool", 
                       "content": observation, 
                       "name": tool_call["name"], 
                       "tool_call_id": tool_call["id"]})
        
        # 如果调用了 Section 工具，则保存章节结果
        if tool_call["name"] == "Section":
            completed_section = cast(Section, observation)

        # 如果调用了搜索工具，则保存来源字符串
        if tool_call["name"] in search_tool_names and configurable.include_source_str:
            source_str += cast(str, observation)
    
    # 处理完所有工具后，决定下一步操作
    state_update = {"messages": result}
    if completed_section:
        # 将已完成的章节写入状态并返回监督器
        state_update["completed_sections"] = [completed_section]
    if configurable.include_source_str and source_str:
        state_update["source_str"] = source_str

    return state_update

async def research_agent_should_continue(state: SectionState) -> str:
    """根据 LLM 是否调用工具，决定继续循环还是停止。"""

    messages = state["messages"]
    last_message = messages[-1]

    if last_message.tool_calls[0]["name"] == "FinishResearch":
        # 研究已完成 - 返回监督器
        return END
    else:
        return "research_agent_tools"
    
"""构建多智能体工作流"""

# 研究智能体工作流
research_builder = StateGraph(SectionState, output=SectionOutputState, config_schema=MultiAgentConfiguration)
research_builder.add_node("research_agent", research_agent)
research_builder.add_node("research_agent_tools", research_agent_tools)
research_builder.add_edge(START, "research_agent") 
research_builder.add_conditional_edges(
    "research_agent",
    research_agent_should_continue,
    ["research_agent_tools", END]
)
research_builder.add_edge("research_agent_tools", "research_agent")

# 监督器工作流
supervisor_builder = StateGraph(ReportState, input=MessagesState, output=ReportStateOutput, config_schema=MultiAgentConfiguration)
supervisor_builder.add_node("supervisor", supervisor)
supervisor_builder.add_node("supervisor_tools", supervisor_tools)
supervisor_builder.add_node("research_team", research_builder.compile())

# 监督器智能体流程
supervisor_builder.add_edge(START, "supervisor")
supervisor_builder.add_conditional_edges(
    "supervisor",
    supervisor_should_continue,
    ["supervisor_tools", END]
)
supervisor_builder.add_edge("research_team", "supervisor")

graph = supervisor_builder.compile()