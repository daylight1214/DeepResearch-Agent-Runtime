"""Deep Research 智能体的图状态定义和数据结构。"""

import operator
from typing import Annotated, Optional

from langchain_core.messages import MessageLikeRepresentation
from langgraph.graph import MessagesState
from pydantic import BaseModel, Field
from typing_extensions import TypedDict


###################
# 结构化输出
###################
class ConductResearch(BaseModel):
    """调用此工具以研究特定主题。"""
    research_topic: str = Field(
        description="The topic to research. Should be a single topic, and should be described in high detail (at least a paragraph).",
    )

class ResearchComplete(BaseModel):
    """调用此工具以指示研究已完成。"""

class Summary(BaseModel):
    """包含关键发现的研究摘要。"""
    
    summary: str
    key_excerpts: str

class ClarifyWithUser(BaseModel):
    """用户澄清请求的模型。"""
    
    need_clarification: bool = Field(
        description="Whether the user needs to be asked a clarifying question.",
    )
    question: str = Field(
        description="A question to ask the user to clarify the report scope",
    )
    verification: str = Field(
        description="Verify message that we will start research after the user has provided the necessary information.",
    )

class ResearchQuestion(BaseModel):
    """用于指导研究的问题和简述。"""
    
    research_brief: str = Field(
        description="A research question that will be used to guide the research.",
    )


###################
# 状态定义
###################

def override_reducer(current_value, new_value):
    """允许覆盖状态值的归约函数。"""
    if isinstance(new_value, dict) and new_value.get("type") == "override":
        return new_value.get("value", new_value)
    else:
        return operator.add(current_value, new_value)
    
class AgentInputState(MessagesState):
    """InputState 仅包含 'messages'。"""

class AgentState(MessagesState):
    """包含消息和研究数据的主智能体状态。"""
    
    supervisor_messages: Annotated[list[MessageLikeRepresentation], override_reducer]
    research_brief: Optional[str]
    raw_notes: Annotated[list[str], override_reducer] = []
    notes: Annotated[list[str], override_reducer] = []
    final_report: str
    # 可观测状态仅记录ID/状态码；记忆正文按需从持久化存储读取。
    memory_retrieved_ids: list[str]
    memory_saved_id: Optional[str]
    memory_read_status: str
    memory_write_status: str
    source_urls: Annotated[list[str], override_reducer] = []

class SupervisorState(TypedDict):
    """管理研究任务的监督器状态。"""
    
    supervisor_messages: Annotated[list[MessageLikeRepresentation], override_reducer]
    research_brief: str
    notes: Annotated[list[str], override_reducer] = []
    research_iterations: int = 0
    source_urls: Annotated[list[str], override_reducer] = []
    raw_notes: Annotated[list[str], override_reducer] = []

class ResearcherState(TypedDict):
    """执行研究的各个研究员状态。"""
    
    researcher_messages: Annotated[list[MessageLikeRepresentation], operator.add]
    tool_call_iterations: int = 0
    research_topic: str
    compressed_research: str
    raw_notes: Annotated[list[str], override_reducer] = []
    source_urls: list[str]
    compression_attempts: int
    compression_output_budget: int
    compression_context: dict[str, int]

class ResearcherOutputState(BaseModel):
    """各个研究员的输出状态。"""
    
    compressed_research: str
    raw_notes: Annotated[list[str], override_reducer] = []
    source_urls: list[str] = []
    compression_attempts: int = 0
    compression_output_budget: int = 0
    compression_context: dict[str, int] = Field(default_factory=dict)
