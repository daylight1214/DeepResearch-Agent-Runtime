from typing import Annotated, List, TypedDict, Literal
from pydantic import BaseModel, Field
import operator

class Section(BaseModel):
    name: str = Field(
        description="Name for this section of the report.",
    )
    description: str = Field(
        description="Brief overview of the main topics and concepts to be covered in this section.",
    )
    research: bool = Field(
        description="Whether to perform web research for this section of the report."
    )
    content: str = Field(
        description="The content of the section."
    )   

class Sections(BaseModel):
    sections: List[Section] = Field(
        description="Sections of the report.",
    )

class SearchQuery(BaseModel):
    search_query: str = Field(None, description="Query for web search.")

class Queries(BaseModel):
    queries: List[SearchQuery] = Field(
        description="List of search queries.",
    )

class Feedback(BaseModel):
    grade: Literal["pass","fail"] = Field(
        description="Evaluation result indicating whether the response meets requirements ('pass') or needs revision ('fail')."
    )
    follow_up_queries: List[SearchQuery] = Field(
        description="List of follow-up search queries.",
    )

class ReportStateInput(TypedDict):
    topic: str # 报告主题
    
class ReportStateOutput(TypedDict):
    final_report: str # 最终报告
    # 仅用于评估
    # 仅当 configurable.include_source_str 为 True 时才包含
    source_str: str # 格式化后的网络搜索来源内容

class ReportState(TypedDict):
    topic: str # 报告主题
    feedback_on_report_plan: Annotated[list[str], operator.add] # 报告计划的反馈列表
    sections: list[Section] # 报告章节列表
    completed_sections: Annotated[list, operator.add] # Send() API 键
    report_sections_from_research: str # 研究已完成的章节内容字符串，供撰写最终章节使用
    final_report: str # 最终报告
    # 仅用于评估
    # 仅当 configurable.include_source_str 为 True 时才包含
    source_str: Annotated[str, operator.add] # 格式化后的网络搜索来源内容

class SectionState(TypedDict):
    topic: str # 报告主题
    section: Section # 报告章节
    search_iterations: int # 已执行的搜索迭代次数
    search_queries: list[SearchQuery] # 搜索查询列表
    source_str: str # 格式化后的网络搜索来源内容
    report_sections_from_research: str # 研究已完成的章节内容字符串，供撰写最终章节使用
    completed_sections: list[Section] # 为 Send() API 在外层状态中复制的最终键

class SectionOutputState(TypedDict):
    completed_sections: list[Section] # 为 Send() API 在外层状态中复制的最终键
    # 仅用于评估
    # 仅当 configurable.include_source_str 为 True 时才包含
    source_str: str # 格式化后的网络搜索来源内容
