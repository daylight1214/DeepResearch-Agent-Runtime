from typing import Literal

from langchain.chat_models import init_chat_model
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig

from langgraph.constants import Send
from langgraph.graph import START, END, StateGraph
from langgraph.types import interrupt, Command

from legacy.state import (
    ReportStateInput,
    ReportStateOutput,
    Sections,
    ReportState,
    SectionState,
    SectionOutputState,
    Queries,
    Feedback
)

from legacy.prompts import (
    report_planner_query_writer_instructions,
    report_planner_instructions,
    query_writer_instructions, 
    section_writer_instructions,
    final_section_writer_instructions,
    section_grader_instructions,
    section_writer_inputs
)

from legacy.configuration import Configuration
from legacy.utils import (
    format_sections, 
    get_config_value, 
    get_search_params, 
    select_and_execute_search,
    get_today_str
)

## 节点 --

async def generate_report_plan(state: ReportState, config: RunnableConfig):
    """生成包含各章节的初始报告计划。
    
    此节点将：
    1. 获取报告结构和搜索参数的配置
    2. 生成搜索查询以收集规划所需的背景信息
    3. 使用这些查询执行网络搜索
    4. 使用 LLM 生成包含各章节的结构化计划
    
    Args:
        state: 当前图状态，包含报告主题
        config: 模型、搜索 API 等的配置
        
    Returns:
        Dict，包含生成的章节
    """

    # 输入
    topic = state["topic"]

    # 获取关于报告计划的反馈列表
    feedback_list = state.get("feedback_on_report_plan", [])

    # 将关于报告计划的反馈合并为一个字符串
    feedback = " /// ".join(feedback_list) if feedback_list else ""

    # 获取配置
    configurable = Configuration.from_runnable_config(config)
    report_structure = configurable.report_structure
    number_of_queries = configurable.number_of_queries
    search_api = get_config_value(configurable.search_api)
    search_api_config = configurable.search_api_config or {}  # 获取配置字典，默认为空
    params_to_pass = get_search_params(search_api, search_api_config)  # 筛选参数

    # 如有需要，将 JSON 对象转换为字符串
    if isinstance(report_structure, dict):
        report_structure = str(report_structure)

    # 设置撰写模型（用于编写查询的模型）
    writer_provider = get_config_value(configurable.writer_provider)
    writer_model_name = get_config_value(configurable.writer_model)
    writer_model_kwargs = get_config_value(configurable.writer_model_kwargs or {})
    writer_model = init_chat_model(model=writer_model_name, model_provider=writer_provider, model_kwargs=writer_model_kwargs) 
    structured_llm = writer_model.with_structured_output(Queries)

    # 格式化系统指令
    system_instructions_query = report_planner_query_writer_instructions.format(
        topic=topic,
        report_organization=report_structure,
        number_of_queries=number_of_queries,
        today=get_today_str()
    )

    # 生成查询
    results = await structured_llm.ainvoke([SystemMessage(content=system_instructions_query),
                                     HumanMessage(content="Generate search queries that will help with planning the sections of the report.")])

    # 网络搜索
    query_list = [query.search_query for query in results.queries]

    # 使用参数执行网络搜索
    source_str = await select_and_execute_search(search_api, query_list, params_to_pass)

    # 格式化系统指令
    system_instructions_sections = report_planner_instructions.format(topic=topic, report_organization=report_structure, context=source_str, feedback=feedback)

    # 设置规划器
    planner_provider = get_config_value(configurable.planner_provider)
    planner_model = get_config_value(configurable.planner_model)
    planner_model_kwargs = get_config_value(configurable.planner_model_kwargs or {})

    # 报告规划器指令
    planner_message = """Generate the sections of the report. Your response must include a 'sections' field containing a list of sections. 
                        Each section must have: name, description, research, and content fields."""

    # 运行规划器
    if planner_model == "claude-3-7-sonnet-latest":
        # 为作为规划模型的 claude-3-7-sonnet-latest 分配思考预算
        planner_llm = init_chat_model(model=planner_model, 
                                      model_provider=planner_provider, 
                                      max_tokens=20_000, 
                                      thinking={"type": "enabled", "budget_tokens": 16_000})

    else:
        # 其他模型不会专门分配思考 token
        planner_llm = init_chat_model(model=planner_model, 
                                      model_provider=planner_provider,
                                      model_kwargs=planner_model_kwargs)
    
    # 生成报告章节
    structured_llm = planner_llm.with_structured_output(Sections)
    report_sections = await structured_llm.ainvoke([SystemMessage(content=system_instructions_sections),
                                             HumanMessage(content=planner_message)])

    # 获取章节
    sections = report_sections.sections

    return {"sections": sections}

def human_feedback(state: ReportState, config: RunnableConfig) -> Command[Literal["generate_report_plan","build_section_with_web_research"]]:
    """获取用户对报告计划的反馈，并确定后续步骤。
    
    此节点将：
    1. 格式化当前报告计划，供用户审核
    2. 通过中断获取反馈
    3. 根据情况转到以下步骤之一：
       - 计划获批时撰写章节
       - 收到反馈时重新生成计划
    
    Args:
        state: 当前图状态，包含待审核的章节
        config: 工作流配置
        
    Returns:
        Command，用于重新生成计划或开始撰写章节
    """

    # 获取章节
    topic = state["topic"]
    sections = state['sections']
    sections_str = "\n\n".join(
        f"Section: {section.name}\n"
        f"Description: {section.description}\n"
        f"Research needed: {'Yes' if section.research else 'No'}\n"
        for section in sections
    )

    # 通过中断获取对报告计划的反馈
    interrupt_message = f"""Please provide feedback on the following report plan. 
                        \n\n{sections_str}\n
                        \nDoes the report plan meet your needs?\nPass 'true' to approve the report plan.\nOr, provide feedback to regenerate the report plan:"""
    
    feedback = interrupt(interrupt_message)

    # 如果用户批准报告计划，则开始撰写章节
    if isinstance(feedback, bool) and feedback is True:
        # 将此情况视为批准，并开始撰写章节
        return Command(goto=[
            Send("build_section_with_web_research", {"topic": topic, "section": s, "search_iterations": 0}) 
            for s in sections 
            if s.research
        ])
    
    # 如果用户提供反馈，则重新生成报告计划
    elif isinstance(feedback, str):
        # 将此内容视为反馈，并追加到现有列表
        return Command(goto="generate_report_plan", 
                       update={"feedback_on_report_plan": [feedback]})
    else:
        raise TypeError(f"Interrupt value of type {type(feedback)} is not supported.")
    
async def generate_queries(state: SectionState, config: RunnableConfig):
    """为研究特定章节生成搜索查询。
    
    此节点使用 LLM，根据章节主题和描述生成有针对性的搜索查询。
    
    Args:
        state: 当前状态，包含章节详情
        config: 配置，包括要生成的查询数量
        
    Returns:
        Dict，包含生成的搜索查询
    """

    # 获取状态
    topic = state["topic"]
    section = state["section"]

    # 获取配置
    configurable = Configuration.from_runnable_config(config)
    number_of_queries = configurable.number_of_queries

    # 生成查询
    writer_provider = get_config_value(configurable.writer_provider)
    writer_model_name = get_config_value(configurable.writer_model)
    writer_model_kwargs = get_config_value(configurable.writer_model_kwargs or {})
    writer_model = init_chat_model(model=writer_model_name, model_provider=writer_provider, model_kwargs=writer_model_kwargs) 
    structured_llm = writer_model.with_structured_output(Queries)

    # 格式化系统指令
    system_instructions = query_writer_instructions.format(topic=topic, 
                                                           section_topic=section.description, 
                                                           number_of_queries=number_of_queries,
                                                           today=get_today_str())

    # 生成查询
    queries = await structured_llm.ainvoke([SystemMessage(content=system_instructions),
                                     HumanMessage(content="Generate search queries on the provided topic.")])

    return {"search_queries": queries.queries}

async def search_web(state: SectionState, config: RunnableConfig):
    """执行章节查询的网络搜索。
    
    此节点将：
    1. 获取已生成的查询
    2. 使用已配置的搜索 API 执行搜索
    3. 将结果整理为可用的背景信息
    
    Args:
        state: 当前状态，包含搜索查询
        config: 搜索 API 配置
        
    Returns:
        Dict，包含搜索结果和更新后的迭代次数
    """

    # 获取状态
    search_queries = state["search_queries"]

    # 获取配置
    configurable = Configuration.from_runnable_config(config)
    search_api = get_config_value(configurable.search_api)
    search_api_config = configurable.search_api_config or {}  # 获取配置字典，默认为空
    params_to_pass = get_search_params(search_api, search_api_config)  # 筛选参数

    # 网络搜索
    query_list = [query.search_query for query in search_queries]

    # 使用参数执行网络搜索
    source_str = await select_and_execute_search(search_api, query_list, params_to_pass)

    return {"source_str": source_str, "search_iterations": state["search_iterations"] + 1}

async def write_section(state: SectionState, config: RunnableConfig) -> Command[Literal[END, "search_web"]]:
    """撰写报告章节，并评估是否需要进一步研究。
    
    此节点将：
    1. 根据搜索结果撰写章节内容
    2. 评估章节质量
    3. 根据评估结果：
       - 质量合格时完成该章节
       - 质量不合格时继续研究
    
    Args:
        state: 当前状态，包含搜索结果和章节信息
        config: 撰写和评估所用的配置
        
    Returns:
        Command，用于完成章节或继续研究
    """

    # 获取状态
    topic = state["topic"]
    section = state["section"]
    source_str = state["source_str"]

    # 获取配置
    configurable = Configuration.from_runnable_config(config)

    # 格式化系统指令
    section_writer_inputs_formatted = section_writer_inputs.format(topic=topic, 
                                                             section_name=section.name, 
                                                             section_topic=section.description, 
                                                             context=source_str, 
                                                             section_content=section.content)

    # 生成章节
    writer_provider = get_config_value(configurable.writer_provider)
    writer_model_name = get_config_value(configurable.writer_model)
    writer_model_kwargs = get_config_value(configurable.writer_model_kwargs or {})
    writer_model = init_chat_model(model=writer_model_name, model_provider=writer_provider, model_kwargs=writer_model_kwargs) 

    section_content = await writer_model.ainvoke([SystemMessage(content=section_writer_instructions),
                                           HumanMessage(content=section_writer_inputs_formatted)])
    
    # 将内容写入章节对象
    section.content = section_content.content

    # 评分提示
    section_grader_message = ("Grade the report and consider follow-up questions for missing information. "
                              "If the grade is 'pass', return empty strings for all follow-up queries. "
                              "If the grade is 'fail', provide specific search queries to gather missing information.")
    
    section_grader_instructions_formatted = section_grader_instructions.format(topic=topic, 
                                                                               section_topic=section.description,
                                                                               section=section.content, 
                                                                               number_of_follow_up_queries=configurable.number_of_queries)

    # 使用规划模型进行反思
    planner_provider = get_config_value(configurable.planner_provider)
    planner_model = get_config_value(configurable.planner_model)
    planner_model_kwargs = get_config_value(configurable.planner_model_kwargs or {})

    if planner_model == "claude-3-7-sonnet-latest":
        # 为作为规划模型的 claude-3-7-sonnet-latest 分配思考预算
        reflection_model = init_chat_model(model=planner_model, 
                                           model_provider=planner_provider, 
                                           max_tokens=20_000, 
                                           thinking={"type": "enabled", "budget_tokens": 16_000}).with_structured_output(Feedback)
    else:
        reflection_model = init_chat_model(model=planner_model, 
                                           model_provider=planner_provider, model_kwargs=planner_model_kwargs).with_structured_output(Feedback)
    # 生成反馈
    feedback = await reflection_model.ainvoke([SystemMessage(content=section_grader_instructions_formatted),
                                        HumanMessage(content=section_grader_message)])

    # 如果章节合格或已达到最大搜索深度，则发布到已完成章节列表
    if feedback.grade == "pass" or state["search_iterations"] >= configurable.max_search_depth:
        # 将章节发布到已完成章节列表
        update = {"completed_sections": [section]}
        if configurable.include_source_str:
            update["source_str"] = source_str
        return Command(update=update, goto=END)

    # 更新现有章节内容和搜索查询
    else:
        return Command(
            update={"search_queries": feedback.follow_up_queries, "section": section},
            goto="search_web"
        )
    
async def write_final_sections(state: SectionState, config: RunnableConfig):
    """以已完成的章节为背景，撰写无需研究的章节。
    
    此节点处理结论或摘要等章节，这些内容基于已研究的章节，而无需直接研究。
    
    Args:
        state: 当前状态，将已完成章节作为背景信息
        config: 撰写模型的配置
        
    Returns:
        Dict，包含新撰写的章节
    """

    # 获取配置
    configurable = Configuration.from_runnable_config(config)

    # 获取状态
    topic = state["topic"]
    section = state["section"]
    completed_report_sections = state["report_sections_from_research"]
    
    # 格式化系统指令
    system_instructions = final_section_writer_instructions.format(topic=topic, section_name=section.name, section_topic=section.description, context=completed_report_sections)

    # 生成章节
    writer_provider = get_config_value(configurable.writer_provider)
    writer_model_name = get_config_value(configurable.writer_model)
    writer_model_kwargs = get_config_value(configurable.writer_model_kwargs or {})
    writer_model = init_chat_model(model=writer_model_name, model_provider=writer_provider, model_kwargs=writer_model_kwargs) 
    
    section_content = await writer_model.ainvoke([SystemMessage(content=system_instructions),
                                           HumanMessage(content="Generate a report section based on the provided sources.")])
    
    # 撰写章节内容
    section.content = section_content.content

    # 将更新后的章节写入已完成章节列表
    return {"completed_sections": [section]}

def gather_completed_sections(state: ReportState):
    """将已完成的章节整理为撰写最终章节时的背景信息。
    
    此节点汇总所有已完成的研究章节，并将其整理为一个背景字符串，用于撰写摘要类章节。
    
    Args:
        state: 当前状态，包含已完成的章节
        
    Returns:
        Dict，包含格式化后的章节背景信息
    """

    # 已完成章节列表
    completed_sections = state["completed_sections"]

    # 将已完成章节格式化为字符串，作为撰写最终章节的背景信息
    completed_report_sections = format_sections(completed_sections)

    return {"report_sections_from_research": completed_report_sections}

def compile_final_report(state: ReportState, config: RunnableConfig):
    """将所有章节汇编为最终报告。
    
    此节点将：
    1. 获取所有已完成的章节
    2. 按照原始计划排列章节
    3. 将它们合并为最终报告
    
    Args:
        state: 当前状态，包含所有已完成的章节
        
    Returns:
        Dict，包含完整报告
    """

    # 获取配置
    configurable = Configuration.from_runnable_config(config)

    # 获取章节
    sections = state["sections"]
    completed_sections = {s.name: s.content for s in state["completed_sections"]}

    # 在保持原有顺序的同时，用已完成的内容更新章节
    for section in sections:
        section.content = completed_sections[section.name]

    # 汇编最终报告
    all_sections = "\n\n".join([s.content for s in sections])

    if configurable.include_source_str:
        return {"final_report": all_sections, "source_str": state["source_str"]}
    else:
        return {"final_report": all_sections}

def initiate_final_section_writing(state: ReportState):
    """为撰写无需研究的章节创建并行任务。
    
    此边函数会找出无需研究的章节，并为每个章节创建并行撰写任务。
    
    Args:
        state: 当前状态，包含所有章节和研究背景信息
        
    Returns:
        用于并行撰写章节的 Send 命令列表
    """

    # 通过 Send() API 并行撰写所有无需研究的章节
    return [
        Send("write_final_sections", {"topic": state["topic"], "section": s, "report_sections_from_research": state["report_sections_from_research"]}) 
        for s in state["sections"] 
        if not s.research
    ]

# 报告章节子图 --
# 添加节点
section_builder = StateGraph(SectionState, output=SectionOutputState)
section_builder.add_node("generate_queries", generate_queries)
section_builder.add_node("search_web", search_web)
section_builder.add_node("write_section", write_section)

# 添加边
section_builder.add_edge(START, "generate_queries")
section_builder.add_edge("generate_queries", "search_web")
section_builder.add_edge("search_web", "write_section")

# 汇总各章节结果并生成初始报告计划的外层图 --
# 添加节点
builder = StateGraph(ReportState, input=ReportStateInput, output=ReportStateOutput, config_schema=Configuration)
builder.add_node("generate_report_plan", generate_report_plan)
builder.add_node("human_feedback", human_feedback)
builder.add_node("build_section_with_web_research", section_builder.compile())
builder.add_node("gather_completed_sections", gather_completed_sections)
builder.add_node("write_final_sections", write_final_sections)
builder.add_node("compile_final_report", compile_final_report)

# 添加边
builder.add_edge(START, "generate_report_plan")
builder.add_edge("generate_report_plan", "human_feedback")
builder.add_edge("build_section_with_web_research", "gather_completed_sections")
builder.add_conditional_edges("gather_completed_sections", initiate_final_section_writing, ["write_final_sections"])
builder.add_edge("write_final_sections", "compile_final_report")
builder.add_edge("compile_final_report", END)

graph = builder.compile()
