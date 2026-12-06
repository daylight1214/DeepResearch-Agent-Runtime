#!/usr/bin/env python

import os
import uuid
import pytest
import asyncio
from pydantic import BaseModel, Field
from langchain.chat_models import init_chat_model
from langsmith import testing as t
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.markdown import Markdown

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

# 导入报告生成智能体
from legacy.graph import builder
from legacy.multi_agent import supervisor_builder

# 初始化 rich 控制台并启用 force_terminal，确保 pytest 捕获 stdout 时仍能输出
console = Console(force_terminal=True, width=120)

class CriteriaGrade(BaseModel):
    """根据特定标准为回答评分。"""
    grade: bool = Field(description="Does the response meet the provided criteria?")
    justification: str = Field(description="The justification for the grade and score, including specific examples from the response.")

# 在测试时创建评估 LLM 的函数
def get_evaluation_llm(eval_model=None):
    """创建并返回评估 LLM。
    
    Args:
        eval_model: 用于评估的模型标识符
                    格式为 "provider:model_name"（例如 "anthropic:claude-3-7-sonnet-latest"）
                    如果为 None，则使用环境变量或默认值
    
    Returns:
        用于生成评估评分的结构化 LLM
    """
    # 依次使用提供的模型、环境变量和默认值
    model_to_use = eval_model or os.environ.get("EVAL_MODEL", "anthropic:claude-3-7-sonnet-latest")
    
    criteria_eval_llm = init_chat_model(model_to_use)
    return criteria_eval_llm.with_structured_output(CriteriaGrade)

RESPONSE_CRITERIA_SYSTEM_PROMPT = """
You are evaluating the quality of a research report. Please assess the report against the following criteria, being especially strict about section relevance.

1. Topic Relevance (Overall): Does the report directly address the user's input topic thoroughly?

2. Section Relevance (Critical): CAREFULLY assess each individual section for relevance to the main topic:
   - Identify each section by its ## header
   - For each section, determine if it is directly relevant to the primary topic
   - Flag any sections that seem tangential, off-topic, or only loosely connected to the main topic
   - A high-quality report should have NO irrelevant sections

3. Structure and Flow: Do the sections flow logically from one to the next, creating a cohesive narrative?

4. Introduction Quality: Does the introduction effectively provide context and set up the scope of the report?

5. Conclusion Quality: Does the conclusion meaningfully summarize key findings and insights from the report?

6. Structural Elements: Does the report use structural elements (e.g., tables, lists) to effectively convey information?

7. Section Headers: Are section headers properly formatted with Markdown (# for title, ## for sections, ### for subsections)?

8. Citations: Does the report properly cite sources in each main body section?

9. Overall Quality: Is the report well-researched, accurate, and professionally written?

Evaluation Instructions:
- Be STRICT about section relevance - ALL sections must clearly connect to the primary topic
- A report with even ONE irrelevant section should be considered flawed
- You must individually mention each section by name and assess its relevance
- Provide specific examples from the report to justify your evaluation for each criterion
- The report fails if any sections are irrelevant to the main topic, regardless of other qualities
""" 

# 定义测试配置的 fixture
@pytest.fixture
def research_agent(request):
    """从命令行或环境变量获取研究智能体类型。"""
    return request.config.getoption("--research-agent") or os.environ.get("RESEARCH_AGENT", "multi_agent")

@pytest.fixture
def search_api(request):
    """从命令行或环境变量获取搜索 API。"""
    return request.config.getoption("--search-api") or os.environ.get("SEARCH_API", "tavily")

@pytest.fixture
def eval_model(request):
    """从命令行或环境变量获取评估模型。"""
    return request.config.getoption("--eval-model") or os.environ.get("EVAL_MODEL", "anthropic:claude-3-7-sonnet-latest")

@pytest.fixture
def models(request, research_agent):
    """根据智能体类型获取模型配置。"""
    if research_agent == "multi_agent":
        return {
            "supervisor_model": (
                request.config.getoption("--supervisor-model") or 
                os.environ.get("SUPERVISOR_MODEL", "anthropic:claude-3-7-sonnet-latest")
            ),
            "researcher_model": (
                request.config.getoption("--researcher-model") or 
                os.environ.get("RESEARCHER_MODEL", "anthropic:claude-3-5-sonnet-latest")
            ),
        }
    else:      # 图工作流智能体
        return {
            "planner_provider": (
                request.config.getoption("--planner-provider") or 
                os.environ.get("PLANNER_PROVIDER", "anthropic")
            ),
            "planner_model": (
                request.config.getoption("--planner-model") or 
                os.environ.get("PLANNER_MODEL", "claude-3-7-sonnet-latest")
            ),
            "writer_provider": (
                request.config.getoption("--writer-provider") or 
                os.environ.get("WRITER_PROVIDER", "anthropic")
            ),
            "writer_model": (
                request.config.getoption("--writer-model") or 
                os.environ.get("WRITER_MODEL", "claude-3-5-sonnet-latest")
            ),
            "max_search_depth": int(
                request.config.getoption("--max-search-depth") or 
                os.environ.get("MAX_SEARCH_DEPTH", "2")
            ),
        }

# 注意：命令行选项在 conftest.py 中定义
# 这些 fixture 仍可使用其中定义的选项

@pytest.mark.langsmith
def test_response_criteria_evaluation(research_agent, search_api, models, eval_model):
    """测试报告是否符合指定的质量标准。"""
    console.print(Panel.fit(
        f"[bold blue]Testing {research_agent} report generation with {search_api} search[/bold blue]",
        title="Test Configuration"
    ))
    
    # 创建模型配置表
    models_table = Table(title="Model Configuration")
    models_table.add_column("Parameter", style="cyan")
    models_table.add_column("Value", style="green")
    
    for key, value in models.items():
        models_table.add_row(key, str(value))
    models_table.add_row("eval_model", eval_model)
    
    console.print(models_table)
    
    # 将输入记录到 LangSmith
    t.log_inputs({
        "agent_type": research_agent, 
        "search_api": search_api,
        "models": models,
        "eval_model": eval_model,
        "test": "report_quality_evaluation",
        "description": f"Testing report quality for {research_agent} with {search_api}"
    })
 
    # 根据参数运行相应的智能体
    if research_agent == "multi_agent":

        # 初始消息
        initial_msg = [{"role": "user", "content": "Give me a high-level overview of MCP (model context protocol). Keep the report to 3 main body sections. One section on the origins of MPC, one section on interesting examples of MCP servers, and one section on the future roadmap for MCP. Report should be written for a developer audience."}]

        # 多智能体方案的检查点保存器
        checkpointer = MemorySaver()
        graph = supervisor_builder.compile(checkpointer=checkpointer)

        # 使用提供的参数创建配置
        config = {
            "thread_id": str(uuid.uuid4()),
            "search_api": search_api,
            "supervisor_model": models.get("supervisor_model"),
            "researcher_model": models.get("researcher_model"),
            "ask_for_clarification": False,             # 不向用户请求澄清，直接继续撰写报告
            "process_search_results": "summarize",             # 可选择进行摘要
        }
        
        thread_config = {"configurable": config}

        # 使用 asyncio 运行工作流
        asyncio.run(graph.ainvoke({"messages": initial_msg}, config=thread_config))
        
        # 两次调用完成后获取最终状态
        final_state = graph.get_state(thread_config)
        report = final_state.values.get('final_report', "No report generated")
        console.print(f"[bold green]Report generated with length: {len(report)} characters[/bold green]")

    elif research_agent == "graph":
        
        # 主题查询
        topic_query = "Give me a high-level overview of MCP (model context protocol). Keep the report to 3 main body sections. One section on the origins of MPC, one section on interesting examples of MCP servers, and one section on the future roadmap for MCP. Report should be written for a developer audience."
   
        # 图工作流方案的检查点保存器
        checkpointer = MemorySaver()
        graph = builder.compile(checkpointer=checkpointer)
        
        # 使用提供的参数配置图工作流智能体
        thread = {"configurable": {
            "thread_id": str(uuid.uuid4()),
            "search_api": search_api,
            "planner_provider": models.get("planner_provider", "anthropic"),
            "planner_model": models.get("planner_model", "claude-3-7-sonnet-latest"),
            "writer_provider": models.get("writer_provider", "anthropic"),
            "writer_model": models.get("writer_model", "claude-3-5-sonnet-latest"),
            "max_search_depth": models.get("max_search_depth", 2),
        }}
        
        async def run_graph_agent(thread):    
            # 运行图，直到触发中断
            async for event in graph.astream({"topic":topic_query}, thread, stream_mode="updates"):
                if '__interrupt__' in event:
                    interrupt_value = event['__interrupt__'][0].value

            # 传入 True 以批准报告计划并继续撰写报告
            async for event in graph.astream(Command(resume=True), thread, stream_mode="updates"):
                # console.print(f"[dim]{event}[/dim]")
                # console.print()
                None
            
            final_state = graph.get_state(thread)
            report = final_state.values.get('final_report', "No report generated")
            return report
    
        report = asyncio.run(run_graph_agent(thread))

    # 使用指定模型获取评估 LLM
    criteria_eval_structured_llm = get_evaluation_llm(eval_model)
    
    # 根据质量标准评估报告
    eval_result = criteria_eval_structured_llm.invoke([
        {"role": "system", "content": RESPONSE_CRITERIA_SYSTEM_PROMPT},
        {"role": "user", "content": f"""\n\n Report: \n\n{report}\n\nEvaluate whether the report meets the criteria and provide detailed justification for your evaluation."""}
    ])

    # 提取章节标题以供分析
    import re
    section_headers = re.findall(r'##\s+([^\n]+)', report)
    
    # 显示生成的报告
    console.print(Panel(
        Markdown(report),
        title="Generated Report",
        border_style="blue"
    ))
    
    # 创建评估结果展示
    result_color = "green" if eval_result.grade else "red"
    result_text = "PASSED" if eval_result.grade else "FAILED"
    
    console.print(Panel.fit(
        f"[bold {result_color}]{result_text}[/bold {result_color}]",
        title="Evaluation Result"
    ))
    
    # 创建章节表格
    sections_table = Table(title="Report Structure Analysis")
    sections_table.add_column("Section", style="cyan")
    sections_table.add_column("Header", style="yellow")
    
    for i, header in enumerate(section_headers, 1):
        sections_table.add_row(f"Section {i}", header)
    
    console.print(sections_table)
    console.print(f"[bold]Total sections found: {len(section_headers)}[/bold]")
    
    # 在面板中显示理由说明
    console.print(Panel(
        eval_result.justification,
        title="Evaluation Justification",
        border_style="yellow"
    ))
    
    # 将输出记录到 LangSmith
    t.log_outputs({
        "report": report,
        "evaluation_result": eval_result.grade,
        "justification": eval_result.justification,
        "report_length": len(report),
        "section_count": len(section_headers),
        "section_headers": section_headers,
    })
    
    # 满足评估标准时测试通过
    assert eval_result.grade