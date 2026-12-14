"""Deep Research 智能体的 LangGraph 主实现。"""

import asyncio
import re
from typing import Literal

from langchain.chat_models import init_chat_model
from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    filter_messages,
    get_buffer_string,
)
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from open_deep_research.configuration import (
    Configuration,
)
from open_deep_research.structured_output import with_validated_structured_output
from open_deep_research.runtime import ToolRuntime
from open_deep_research.runtime.memory import workflow_memory, render_memories, MemoryStorageError
from open_deep_research.runtime.observability import configure_tracing
from open_deep_research.model_options import model_options
from open_deep_research.runtime.context import (
    compress_with_budget, CompressionIncompleteError, prepare_compression_context,
)
from open_deep_research.source_policy import source_urls_from_messages, is_allowed_source_url, report_source_check
from open_deep_research.prompts import (
    clarify_with_user_instructions,
    final_report_generation_prompt,
    lead_researcher_prompt,
    research_system_prompt,
    transform_messages_into_research_topic_prompt,
)
from open_deep_research.state import (
    AgentInputState,
    AgentState,
    ClarifyWithUser,
    ConductResearch,
    ResearchComplete,
    ResearcherOutputState,
    ResearcherState,
    ResearchQuestion,
    SupervisorState,
)
# 辅助能力按职责导入，主文件继续保留节点与路由这条阅读主线。
from open_deep_research.runtime.tools.search import anthropic_websearch_called, openai_websearch_called
from open_deep_research.runtime.tools.catalog import get_all_tools, think_tool
from open_deep_research.model_utils import get_api_key_for_model, get_model_token_limit, is_token_limit_exceeded
from open_deep_research.message_utils import get_notes_from_tool_calls, get_today_str, remove_up_to_last_ai_message

# 初始化可配置模型，供智能体整个流程使用
configurable_model = init_chat_model(
    configurable_fields=("model", "max_tokens", "api_key", "extra_body"),
)

async def clarify_with_user(state: AgentState, config: RunnableConfig) -> Command[Literal["write_research_brief", "__end__"]]:
    """分析用户消息；研究范围不清晰时提出澄清问题。
    
    此函数判断是否需要在开始研究前澄清用户请求。如果未启用澄清或无需澄清，
    则直接开始研究。
    
    Args:
        state: 当前智能体状态，包含用户消息
        config: 运行时配置，包含模型设置和偏好
        
    Returns:
        Command，用于以澄清问题结束流程，或继续生成研究简述
    """
    # 步骤 1：检查配置中是否启用了澄清
    configurable = Configuration.from_runnable_config(config)
    if not configurable.allow_clarification:
        # 跳过澄清步骤，直接开始研究
        return Command(goto="write_research_brief")
    
    # 步骤 2：准备模型以进行结构化澄清分析
    messages = state["messages"]
    model_config = {
        **model_options(configurable.research_model, configurable.deepseek_thinking_enabled),
        "model": configurable.research_model,
        "max_tokens": configurable.research_model_max_tokens,
        "api_key": get_api_key_for_model(configurable.research_model, config),
        "tags": ["langsmith:nostream"]
    }
    
    # 配置模型的结构化输出和重试逻辑
    clarification_model = (
        with_validated_structured_output(
            configurable_model, ClarifyWithUser,
            max_attempts=configurable.max_structured_output_retries,
        )
        .with_config(model_config)
    )
    
    # 步骤 3：分析是否需要澄清
    prompt_content = clarify_with_user_instructions.format(
        messages=get_buffer_string(messages), 
        date=get_today_str()
    )
    response = await clarification_model.ainvoke([HumanMessage(content=prompt_content)])
    
    # 步骤 4：根据澄清分析结果进行路由
    if response.need_clarification:
        # 以向用户提出澄清问题结束
        return Command(
            goto=END, 
            update={"messages": [AIMessage(content=response.question)]}
        )
    else:
        # 通过确认消息继续研究
        return Command(
            goto="write_research_brief", 
            update={"messages": [AIMessage(content=response.verification)]}
        )


async def write_research_brief(state: AgentState, config: RunnableConfig) -> Command[Literal["research_supervisor"]]:
    """将用户消息整理为结构化研究简述，并初始化监督器。
    
    此函数分析用户消息，并生成用于指导研究监督器的聚焦研究简述。
    同时使用适当的提示和指令设置监督器的初始上下文。
    
    Args:
        state: 当前智能体状态，包含用户消息
        config: 运行时配置，包含模型设置
        
    Returns:
        Command，用于携带已初始化的上下文继续执行研究监督器
    """
    # 步骤 1：设置研究模型以生成结构化输出
    configurable = Configuration.from_runnable_config(config)
    research_model_config = {
        **model_options(configurable.research_model, configurable.deepseek_thinking_enabled),
        "model": configurable.research_model,
        "max_tokens": configurable.research_model_max_tokens,
        "api_key": get_api_key_for_model(configurable.research_model, config),
        "tags": ["langsmith:nostream"]
    }
    
    # 配置模型以生成结构化研究问题
    research_model = (
        with_validated_structured_output(
            configurable_model, ResearchQuestion,
            max_attempts=configurable.max_structured_output_retries,
        )
        .with_config(research_model_config)
    )
    
    # 步骤 2：根据用户消息生成结构化研究简述
    prompt_content = transform_messages_into_research_topic_prompt.format(
        messages=get_buffer_string(state.get("messages", [])),
        date=get_today_str()
    )
    response = await research_model.ainvoke([HumanMessage(content=prompt_content)])

    # 简述仍根据当前用户输入生成；历史记忆只在之后作为Supervisor的参考资料。
    manager, owner = workflow_memory(config, configurable.memory_enabled)
    memories = []
    memory_read_status = "missing_identity" if configurable.memory_enabled else "disabled"
    if manager is not None:
        try:
            memories = await manager.recall(owner, response.research_brief)
            memory_read_status = "hit" if memories else "no_match"
        except MemoryStorageError:
            # 记忆是可选增强：存储不可用时继续原研究，但明确报告状态，不冒充命中。
            memory_read_status = "unavailable"
    
    # 步骤 3：使用研究简述和指令初始化监督器
    supervisor_system_prompt = lead_researcher_prompt.format(
        date=get_today_str(),
        max_concurrent_research_units=configurable.max_concurrent_research_units,
        max_researcher_iterations=configurable.max_researcher_iterations
    )
    
    return Command(
        goto="research_supervisor", 
        update={
            # 新研究重新建立来源账本，不把上一任务的引用当成本次检索证据。
            "source_urls": {"type": "override", "value": []},
            "research_brief": response.research_brief,
            "memory_retrieved_ids": [memory.id for memory in memories],
            "memory_saved_id": None,
            "memory_read_status": memory_read_status,
            "memory_write_status": "not_attempted",
            "supervisor_messages": {
                "type": "override",
                "value": [
                    SystemMessage(content=supervisor_system_prompt),
                    HumanMessage(content=response.research_brief),
                    *([HumanMessage(content=render_memories(memories))] if memories else []),
                ]
            }
        }
    )


async def supervisor(state: SupervisorState, config: RunnableConfig) -> Command[Literal["supervisor_tools"]]:
    """担任首席研究监督器，规划研究策略并将任务分派给研究员。
    
    监督器分析研究简述，并决定如何将研究拆分为可管理的任务。它可以使用 think_tool
    制定策略、使用 ConductResearch 将任务分派给子研究员，或在对研究结果满意时调用
    ResearchComplete。
    
    Args:
        state: 当前监督器状态，包含消息和研究上下文
        config: 运行时配置，包含模型设置
        
    Returns:
        Command，用于继续执行 supervisor_tools 以调用工具
    """
    # 步骤 1：为监督器模型配置可用工具
    configurable = Configuration.from_runnable_config(config)
    research_model_config = {
        **model_options(configurable.research_model, configurable.deepseek_thinking_enabled),
        "model": configurable.research_model,
        "max_tokens": configurable.research_model_max_tokens,
        "api_key": get_api_key_for_model(configurable.research_model, config),
        "tags": ["langsmith:nostream"]
    }
    
    # 可用工具：研究任务分派、完成状态通知和策略思考
    lead_researcher_tools = [ConductResearch, ResearchComplete, think_tool]
    
    # 配置模型工具、重试逻辑和模型设置
    research_model = (
        configurable_model
        .bind_tools(lead_researcher_tools)
        .with_retry(stop_after_attempt=configurable.max_structured_output_retries)
        .with_config(research_model_config)
    )
    
    # 步骤 2：根据当前上下文生成监督器响应
    supervisor_messages = state.get("supervisor_messages", [])
    response = await research_model.ainvoke(supervisor_messages)
    
    # 步骤 3：更新状态并继续执行工具
    return Command(
        goto="supervisor_tools",
        update={
            "supervisor_messages": [response],
            "research_iterations": state.get("research_iterations", 0) + 1
        }
    )

async def supervisor_tools(state: SupervisorState, config: RunnableConfig) -> Command[Literal["supervisor", "__end__"]]:
    """执行监督器调用的工具，包括研究任务分派和策略思考。
    
    此函数处理三种监督器工具调用：
    1. think_tool - 策略性反思，并继续对话
    2. ConductResearch - 将研究任务分派给子研究员
    3. ResearchComplete - 指示研究阶段已完成
    
    Args:
        state: 当前监督器状态，包含消息和迭代次数
        config: 运行时配置，包含研究限制和模型设置
        
    Returns:
        Command，用于继续监督循环或结束研究阶段
    """
    # 步骤 1：提取当前状态并检查退出条件
    configurable = Configuration.from_runnable_config(config)
    supervisor_messages = state.get("supervisor_messages", [])
    research_iterations = state.get("research_iterations", 0)
    most_recent_message = supervisor_messages[-1]
    
    # 定义研究阶段的退出条件
    exceeded_allowed_iterations = research_iterations > configurable.max_researcher_iterations
    no_tool_calls = not most_recent_message.tool_calls
    research_complete_tool_call = any(
        tool_call["name"] == "ResearchComplete" 
        for tool_call in most_recent_message.tool_calls
    )
    
    # 满足任一终止条件时退出
    if exceeded_allowed_iterations or no_tool_calls or research_complete_tool_call:
        return Command(
            goto=END,
            update={
                "notes": get_notes_from_tool_calls(supervisor_messages),
                "research_brief": state.get("research_brief", "")
            }
        )
    
    # 步骤 2：统一处理所有工具调用（think_tool 和 ConductResearch）
    all_tool_messages = []
    update_payload = {"supervisor_messages": []}
    
    # 处理 think_tool 调用（策略性反思）
    think_tool_calls = [
        tool_call for tool_call in most_recent_message.tool_calls 
        if tool_call["name"] == "think_tool"
    ]
    
    for tool_call in think_tool_calls:
        reflection_content = tool_call["args"]["reflection"]
        all_tool_messages.append(ToolMessage(
            content=f"Reflection recorded: {reflection_content}",
            name="think_tool",
            tool_call_id=tool_call["id"]
        ))
    
    # 处理 ConductResearch 调用（分派研究任务）
    conduct_research_calls = [
        tool_call for tool_call in most_recent_message.tool_calls 
        if tool_call["name"] == "ConductResearch"
    ]
    
    if conduct_research_calls:
        try:
            # 限制并发研究单元数量，以避免资源耗尽
            allowed_conduct_research_calls = conduct_research_calls[:configurable.max_concurrent_research_units]
            overflow_conduct_research_calls = conduct_research_calls[configurable.max_concurrent_research_units:]
            
            # 并行执行研究任务
            research_tasks = [
                researcher_subgraph.ainvoke({
                    "researcher_messages": [
                        HumanMessage(content=tool_call["args"]["research_topic"])
                    ],
                    "research_topic": tool_call["args"]["research_topic"]
                }, config) 
                for tool_call in allowed_conduct_research_calls
            ]
            
            tool_results = await asyncio.gather(*research_tasks)
            
            # 根据研究结果创建工具消息
            for observation, tool_call in zip(tool_results, allowed_conduct_research_calls):
                all_tool_messages.append(ToolMessage(
                    content=observation.get("compressed_research", "Error synthesizing research report: Maximum retries exceeded"),
                    name=tool_call["name"],
                    tool_call_id=tool_call["id"]
                ))
            
            # 对超出限制的研究调用返回错误消息
            for overflow_call in overflow_conduct_research_calls:
                all_tool_messages.append(ToolMessage(
                    content=f"Error: Did not run this research as you have already exceeded the maximum number of concurrent research units. Please try again with {configurable.max_concurrent_research_units} or fewer research units.",
                    name="ConductResearch",
                    tool_call_id=overflow_call["id"]
                ))
            
            # 汇总所有研究结果中的原始笔记
            update_payload["source_urls"] = [url for observation in tool_results for url in observation.get("source_urls", [])]
            raw_notes_concat = "\n".join([
                "\n".join(observation.get("raw_notes", [])) 
                for observation in tool_results
            ])
            
            if raw_notes_concat:
                update_payload["raw_notes"] = [raw_notes_concat]
                
        except CompressionIncompleteError:
            # 压缩不完整是明确失败，不能被旧兜底吞掉后继续写看似完整的报告。
            raise
        except Exception as e:
            # 处理研究执行错误
            if is_token_limit_exceeded(e, configurable.research_model) or True:
                # 超出 token 限制或发生其他错误 - 结束研究阶段
                return Command(
                    goto=END,
                    update={
                        "notes": get_notes_from_tool_calls(supervisor_messages),
                        "research_brief": state.get("research_brief", "")
                    }
                )
    
    # 步骤 3：返回包含所有工具结果的命令
    update_payload["supervisor_messages"] = all_tool_messages
    return Command(
        goto="supervisor",
        update=update_payload
    ) 

# 监督器子图构建
# 创建用于管理研究任务分派和协调的监督器工作流
supervisor_builder = StateGraph(SupervisorState, config_schema=Configuration)

# 添加用于研究管理的监督器节点
supervisor_builder.add_node("supervisor", supervisor)           # 监督器主逻辑
supervisor_builder.add_node("supervisor_tools", supervisor_tools)  # 工具执行处理程序

# 定义监督器工作流边
supervisor_builder.add_edge(START, "supervisor")  # 监督器入口点

# 编译监督器子图，供主工作流使用
supervisor_subgraph = supervisor_builder.compile()

async def researcher(state: ResearcherState, config: RunnableConfig) -> Command[Literal["researcher_tools"]]:
    """针对特定主题开展聚焦研究的研究员。
    
    此研究员接收监督器分配的特定研究主题，并使用可用工具（搜索、think_tool、MCP 工具）
    收集全面信息。它可以在搜索之间使用 think_tool 制定策略。
    
    Args:
        state: 当前研究员状态，包含消息和主题上下文
        config: 运行时配置，包含模型设置和可用工具
        
    Returns:
        Command，用于继续执行 researcher_tools 以调用工具
    """
    # 步骤 1：加载配置并验证工具可用性
    configurable = Configuration.from_runnable_config(config)
    researcher_messages = state.get("researcher_messages", [])
    
    # 获取所有可用的研究工具（搜索、MCP、think_tool）
    tools = await get_all_tools(config)
    if len(tools) == 0:
        raise ValueError(
            "No tools found to conduct research: Please configure either your "
            "search API or add MCP tools to your configuration."
        )
    
    # 步骤 2：为研究员模型配置工具
    research_model_config = {
        **model_options(configurable.research_model, configurable.deepseek_thinking_enabled),
        "model": configurable.research_model,
        "max_tokens": configurable.research_model_max_tokens,
        "api_key": get_api_key_for_model(configurable.research_model, config),
        "tags": ["langsmith:nostream"]
    }
    
    # 如果有 MCP 上下文，则将其加入系统提示
    researcher_prompt = research_system_prompt.format(
        mcp_prompt=configurable.mcp_prompt or "", 
        date=get_today_str()
    )
    if configurable.source_allowed_domains:
        researcher_prompt += (
            "\n本任务仅允许以下来源域及其子域：" + ", ".join(configurable.source_allowed_domains)
            + f"。至少收集{configurable.source_min_citations}个不同页面，同页不同锚点不算不同来源。"
            "搜索结果会被服务端过滤；找不到时调整查询，不要编造链接。"
        )
    
    # 配置模型工具、重试逻辑和其他设置
    research_model = (
        configurable_model
        .bind_tools(tools)
        .with_retry(stop_after_attempt=configurable.max_structured_output_retries)
        .with_config(research_model_config)
    )
    
    # 步骤 3：结合系统上下文生成研究员响应
    messages = [SystemMessage(content=researcher_prompt)] + researcher_messages
    response = await research_model.ainvoke(messages)
    
    # 步骤 4：更新状态并继续执行工具
    return Command(
        goto="researcher_tools",
        update={
            "researcher_messages": [response],
            "tool_call_iterations": state.get("tool_call_iterations", 0) + 1
        }
    )

async def researcher_tools(state: ResearcherState, config: RunnableConfig) -> Command[Literal["researcher", "compress_research"]]:
    """执行研究员调用的工具，包括搜索工具和策略思考。
    
    此函数处理多种研究员工具调用：
    1. think_tool - 策略性反思，并继续研究对话
    2. 搜索工具（tavily_search、web_search）- 收集信息
    3. MCP 工具 - 外部工具集成
    4. ResearchComplete - 指示单项研究任务已完成
    
    Args:
        state: 当前研究员状态，包含消息和迭代次数
        config: 运行时配置，包含研究限制和工具设置
        
    Returns:
        Command，用于继续研究循环或进入压缩阶段
    """
    # 步骤 1：提取当前状态并检查提前退出条件
    configurable = Configuration.from_runnable_config(config)
    researcher_messages = state.get("researcher_messages", [])
    most_recent_message = researcher_messages[-1]
    
    # 如果没有进行工具调用（包括原生网络搜索），则提前退出
    has_tool_calls = bool(most_recent_message.tool_calls)
    has_native_search = (
        openai_websearch_called(most_recent_message) or 
        anthropic_websearch_called(most_recent_message)
    )
    
    if not has_tool_calls and not has_native_search:
        return Command(goto="compress_research")
    
    # 步骤 2：处理其他工具调用（搜索、MCP 工具等）
    tools = await get_all_tools(config)
    # 每次节点调用创建批内 Runtime；不是所有研究员共享的全局限流器。
    runtime = ToolRuntime(
        tools, timeout_seconds=configurable.tool_timeout_seconds,
        max_concurrency=configurable.tool_max_concurrency,
    )
    
    # 并行执行所有工具调用
    tool_calls = most_recent_message.tool_calls
    # 普通工具错误作为结果返回，不因一个未知名称丢掉同批正常工具的结果。
    results = await runtime.execute_many(tool_calls, config)
    
    # 根据执行结果创建工具消息
    # 保留 tool_call_id 与原提交顺序，模型才能将每条观察匹配到对应调用。
    tool_outputs = [result.to_message() for result in results]
    
    # 步骤 3：检查后续退出条件（处理工具后）
    exceeded_iterations = state.get("tool_call_iterations", 0) >= configurable.max_react_tool_calls
    research_complete_called = any(
        tool_call["name"] == "ResearchComplete" 
        for tool_call in most_recent_message.tool_calls
    )
    
    if exceeded_iterations or research_complete_called:
        # 结束研究并继续压缩
        return Command(
            goto="compress_research",
            update={"researcher_messages": tool_outputs}
        )
    
    # 使用工具结果继续研究循环
    return Command(
        goto="researcher",
        update={"researcher_messages": tool_outputs}
    )

async def compress_research(state: ResearcherState, config: RunnableConfig):
    """生成完整的紧凑笔记，并将真实工具来源作为独立状态交给上游。"""
    configurable = Configuration.from_runnable_config(config)
    researcher_messages = state.get("researcher_messages", [])
    sources = [url for url in source_urls_from_messages(researcher_messages)
               if is_allowed_source_url(url, configurable.source_allowed_domains)]
    # 只在结束研究后转换历史；实时Researcher/Runtime仍使用原AI/tool成对消息。
    context = prepare_compression_context(
        researcher_messages, research_topic=state.get("research_topic", ""),
        format_style=configurable.compression_context_format,
    )

    def factory(budget):
        """只调整受限输出预算，不删除研究历史来掩盖模型失败。"""
        return configurable_model.with_config({
            **model_options(configurable.compression_model, configurable.deepseek_thinking_enabled),
            "model": configurable.compression_model, "max_tokens": budget,
            "api_key": get_api_key_for_model(configurable.compression_model, config),
            "tags": ["langsmith:nostream"],
        })

    compressed = await compress_with_budget(
        factory, context.messages,
        initial_tokens=min(configurable.compression_model_max_tokens, configurable.compression_max_output_tokens),
        max_tokens=configurable.compression_max_output_tokens,
        source_urls=sources, max_attempts=configurable.compression_max_attempts,
        input_token_budget=configurable.compression_input_token_budget,
    )
    raw_notes_content = "\n".join([
        str(message.content) 
        for message in filter_messages(researcher_messages, include_types=["tool", "ai"])
    ])
    return {
        "compressed_research": compressed.text, "raw_notes": [raw_notes_content],
        "source_urls": list(compressed.source_urls),
        "compression_attempts": compressed.attempts,
        "compression_output_budget": compressed.output_tokens_budget,
        "compression_context": {
            **context.metadata,
            "compact_format": int(configurable.compression_context_format == "compact" and context.readonly_projection),
            **({"estimated_input_tokens": compressed.estimated_input_tokens,
                "input_token_budget": compressed.input_token_budget,
                "input_estimation_utf8_bytes_v1": 1} if compressed.input_token_budget is not None else {}),
        },
    }

# 研究员子图构建
# 创建研究员工作流，以针对特定主题开展聚焦研究
researcher_builder = StateGraph(
    ResearcherState, 
    output=ResearcherOutputState, 
    config_schema=Configuration
)

# 添加用于执行研究和压缩的研究员节点
researcher_builder.add_node("researcher", researcher)                 # 研究员主逻辑
researcher_builder.add_node("researcher_tools", researcher_tools)     # 工具执行处理程序
researcher_builder.add_node("compress_research", compress_research)   # 研究压缩
# 定义研究员工作流边
researcher_builder.add_edge(START, "researcher")           # 研究员入口点
researcher_builder.add_edge("compress_research", END)      # 压缩后的出口点
# 编译研究员子图，供监督器并行执行
researcher_subgraph = researcher_builder.compile()

class ReportValidationError(RuntimeError):
    """有限修正后仍不能满足报告约束；只携带错误码，不泄露模型原文。"""

    def __init__(self, codes):
        self.error_codes = tuple(dict.fromkeys(codes))
        super().__init__("Final report constraints failed: " + ", ".join(self.error_codes))


async def final_report_generation(state: AgentState, config: RunnableConfig):
    """生成最终的综合研究报告，并在超出 token 限制时进行重试。
    
    此函数使用已配置的报告生成模型，将收集到的所有研究发现综合为结构清晰、内容全面的最终报告。
    
    Args:
        state: 智能体状态，包含研究发现和上下文
        config: 运行时配置，包含模型设置和 API 密钥
        
    Returns:
        Dictionary，包含最终报告和已清理的状态
    """
    # 步骤 1：提取研究发现并准备清理状态
    notes = state.get("notes", [])
    cleared_state = {"notes": {"type": "override", "value": []}}
    findings = "\n".join(notes)
    source_urls = list(dict.fromkeys(state.get("source_urls", [])))
    
    # 步骤 2：配置最终报告生成模型
    configurable = Configuration.from_runnable_config(config)
    writer_model_config = {
        **model_options(configurable.final_report_model, configurable.deepseek_thinking_enabled),
        "model": configurable.final_report_model,
        "max_tokens": configurable.final_report_model_max_tokens,
        "api_key": get_api_key_for_model(configurable.final_report_model, config),
        "tags": ["langsmith:nostream"]
    }
    if configurable.source_allowed_domains:
        available = report_source_check("", source_urls, configurable.source_allowed_domains,
                                        configurable.source_min_citations).available_urls
        if len(available) < configurable.source_min_citations:
            # 缺少实际证据不能靠报告重写补齐，提前明确失败以节省调用。
            raise ReportValidationError(["insufficient_retrieved_sources"])
    
    # 步骤 3：生成报告，并在超出 token 限制时重试
    max_retries = 3
    current_retry = 0
    findings_token_limit = None
    validation_attempts = 0
    validation_feedback = ""
    
    while current_retry <= max_retries:
        try:
            # 创建包含所有研究上下文的综合提示
            final_report_prompt = final_report_generation_prompt.format(
                research_brief=state.get("research_brief", ""),
                messages=get_buffer_string(state.get("messages", [])),
                findings=findings,
                date=get_today_str()
            )
            if configurable.source_allowed_domains:
                final_report_prompt += (
                    "\n来源硬性约束：只能引用以下实际工具取得的页面，不要添加其他链接。"
                    f"至少引用{configurable.source_min_citations}个不同页面，同页不同锚点只计一个。\n"
                    + "\n".join(source_urls)
                )
            if configurable.report_max_cjk_chars is not None:
                final_report_prompt += f"\n正文最多{configurable.report_max_cjk_chars}个汉字，精简表达，完整结束。"
            if validation_feedback:
                final_report_prompt += "\n上次输出未通过约束，请重新生成完整报告：" + validation_feedback
            
            # 生成最终报告
            final_report = await configurable_model.with_config(writer_model_config).ainvoke([
                HumanMessage(content=final_report_prompt)
            ])
            # 节点正常返回不等于报告成功；不能把空正文当作有效研究产出。
            if not final_report.content:
                raise ValueError("Model returned an empty final report")
            codes = []
            if any(str(final_report.response_metadata.get(key, "")).lower() in {"length", "max_tokens"}
                   for key in ("finish_reason", "stop_reason")):
                codes.append("report_truncated")
            if configurable.source_allowed_domains:
                checked = report_source_check(
                    str(final_report.content), source_urls, configurable.source_allowed_domains,
                    configurable.source_min_citations,
                )
                codes.extend(checked.error_codes)
            if configurable.report_max_cjk_chars is not None and len(re.findall(r"[\u4e00-\u9fff]", str(final_report.content))) > configurable.report_max_cjk_chars:
                codes.append("report_too_long")
            if codes:
                # 修正次数和原 token 重试总循环均有限；不截断正文或补造来源来凑通过。
                if validation_attempts >= configurable.report_max_revisions:
                    raise ReportValidationError(codes)
                validation_attempts += 1
                current_retry += 1
                validation_feedback = ", ".join(codes)
                continue
            
            # 仅在报告通过已有校验后保存；失败/截断/重写中的报告不能成为长期记忆。
            manager, owner = workflow_memory(config, configurable.memory_enabled)
            saved_id = None
            memory_write_status = "missing_identity" if configurable.memory_enabled else "disabled"
            if manager is not None:
                try:
                    saved_id = await manager.remember(owner, state.get("research_brief", ""),
                                                      str(final_report.content), source_urls)
                    memory_write_status = "saved"
                except (MemoryStorageError, ValueError):
                    # 不让可选存储故障改变已通过校验的报告；状态码供演示和诊断。
                    memory_write_status = "unavailable"
            # 返回成功生成的报告
            return {
                "final_report": final_report.content, 
                "memory_saved_id": saved_id, "memory_write_status": memory_write_status,
                "messages": [final_report],
                **cleared_state
            }
            
        except ReportValidationError:
            raise
        except Exception as e:
            # 通过逐步截断处理 token 超限错误
            if is_token_limit_exceeded(e, configurable.final_report_model):
                current_retry += 1
                
                if current_retry == 1:
                    # 首次重试：确定初始截断限制
                    model_token_limit = get_model_token_limit(configurable.final_report_model)
                    if not model_token_limit:
                        return {
                            "final_report": f"Error generating final report: Token limit exceeded, however, we could not determine the model's maximum context length. Please update the model map in deep_researcher/utils.py with this information. {e}",
                            "messages": [AIMessage(content="Report generation failed due to token limits")],
                            **cleared_state
                        }
                    # 将 token 限制的 4 倍作为截断时的字符数近似值
                    findings_token_limit = model_token_limit * 4
                else:
                    # 后续每次重试都将限制减少 10%
                    findings_token_limit = int(findings_token_limit * 0.9)
                
                # 截断研究发现并重试
                findings = findings[:findings_token_limit]
                continue
            else:
                # 非 token 超限错误：立即返回错误
                return {
                    "final_report": f"Error generating final report: {e}",
                    "messages": [AIMessage(content="Report generation failed due to an error")],
                    **cleared_state
                }
    
    # 步骤 4：所有重试次数用尽时返回失败结果
    return {
        "final_report": "Error generating final report: Maximum retries exceeded",
        "messages": [AIMessage(content="Report generation failed after maximum retries")],
        **cleared_state
    }

# Deep Research 主图构建
# 创建从用户输入到最终报告的完整深度研究工作流
deep_researcher_builder = StateGraph(
    AgentState, 
    input=AgentInputState, 
    config_schema=Configuration
)

# 添加完整研究流程的主工作流节点
deep_researcher_builder.add_node("clarify_with_user", clarify_with_user)           # 用户澄清阶段
deep_researcher_builder.add_node("write_research_brief", write_research_brief)     # 研究规划阶段
deep_researcher_builder.add_node("research_supervisor", supervisor_subgraph)       # 研究执行阶段
deep_researcher_builder.add_node("final_report_generation", final_report_generation)  # 报告生成阶段
# 定义主工作流边以按顺序执行
deep_researcher_builder.add_edge(START, "clarify_with_user")                       # 入口点
deep_researcher_builder.add_edge("research_supervisor", "final_report_generation") # 从研究阶段进入报告阶段
deep_researcher_builder.add_edge("final_report_generation", END)                   # 最终出口点
# 编译完整的深度研究工作流
deep_researcher = configure_tracing(deep_researcher_builder.compile())
