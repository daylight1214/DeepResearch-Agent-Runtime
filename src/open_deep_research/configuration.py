"""Open Deep Research 系统的配置管理。"""

import os
import json
from enum import Enum
from typing import Any, List, Literal, Optional

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field, field_validator
from open_deep_research.runtime.mcp.config import MCPServerConfig
from open_deep_research.source_policy import validate_source_domains


class SearchAPI(Enum):
    """可用搜索 API 提供方的枚举。"""
    
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    TAVILY = "tavily"
    NONE = "none"

class MCPConfig(BaseModel):
    """Model Context Protocol (MCP) 服务器的配置。"""
    
    url: Optional[str] = Field(
        default=None,
        optional=True,
    )
    """MCP 服务器的 URL"""
    tools: Optional[List[str]] = Field(
        default=None,
        optional=True,
    )
    """可提供给 LLM 使用的工具"""
    auth_required: Optional[bool] = Field(
        default=False,
        optional=True,
    )
    """MCP 服务器是否需要身份验证"""

class Configuration(BaseModel):
    """Deep Research 智能体的主配置类。"""

    deepseek_thinking_enabled: bool = Field(
        default=False, description="DeepSeek 思考模式；预算有限时关闭，避免只输出思考而没有正文",
    )

    # from_runnable_config 会自动读取同名大写环境变量；Field 约束拦截无效配置。
    tool_timeout_seconds: float = Field(
        default=60.0, gt=0, description="单次本地工具执行超时秒数，不包含排队时间",
    )
    """单次工具执行超时；不包含等待并发槽位的时间。"""
    tool_max_concurrency: int = Field(
        default=5, ge=1, description="单个研究员工具批次的最大并发数",
    )
    """单个研究员工具批次允许同时执行的工具数量。"""
    
    # 通用配置
    max_structured_output_retries: int = Field(
        default=3,
        metadata={
            "x_oap_ui_config": {
                "type": "number",
                "default": 3,
                "min": 1,
                "max": 10,
                "description": "Maximum number of retries for structured output calls from models"
            }
        }
    )
    allow_clarification: bool = Field(
        default=True,
        metadata={
            "x_oap_ui_config": {
                "type": "boolean",
                "default": True,
                "description": "Whether to allow the researcher to ask the user clarifying questions before starting research"
            }
        }
    )
    max_concurrent_research_units: int = Field(
        default=5,
        metadata={
            "x_oap_ui_config": {
                "type": "slider",
                "default": 5,
                "min": 1,
                "max": 20,
                "step": 1,
                "description": "Maximum number of research units to run concurrently. This will allow the researcher to use multiple sub-agents to conduct research. Note: with more concurrency, you may run into rate limits."
            }
        }
    )
    # 研究配置
    search_max_queries_per_call: Optional[int] = Field(default=None, ge=1)
    search_max_results_per_query: Optional[int] = Field(default=None, ge=1, le=10)
    source_allowed_domains: List[str] = Field(
        default_factory=list, description="显式允许的来源域；空列表不限制，不自动猜测官方域名",
    )
    source_min_citations: int = Field(default=2, ge=1)
    report_max_cjk_chars: Optional[int] = Field(default=None, ge=1)
    report_max_revisions: int = Field(default=2, ge=0, le=3)
    # 默认 None 保持原行为；低预算验收可明确限制工具内的查询和网页摘要数量。
    search_api: SearchAPI = Field(
        default=SearchAPI.TAVILY,
        metadata={
            "x_oap_ui_config": {
                "type": "select",
                "default": "tavily",
                "description": "Search API to use for research. NOTE: Make sure your Researcher Model supports the selected search API.",
                "options": [
                    {"label": "Tavily", "value": SearchAPI.TAVILY.value},
                    {"label": "OpenAI Native Web Search", "value": SearchAPI.OPENAI.value},
                    {"label": "Anthropic Native Web Search", "value": SearchAPI.ANTHROPIC.value},
                    {"label": "None", "value": SearchAPI.NONE.value}
                ]
            }
        }
    )
    max_researcher_iterations: int = Field(
        default=6,
        metadata={
            "x_oap_ui_config": {
                "type": "slider",
                "default": 6,
                "min": 1,
                "max": 10,
                "step": 1,
                "description": "Maximum number of research iterations for the Research Supervisor. This is the number of times the Research Supervisor will reflect on the research and ask follow-up questions."
            }
        }
    )
    max_react_tool_calls: int = Field(
        default=10,
        metadata={
            "x_oap_ui_config": {
                "type": "slider",
                "default": 10,
                "min": 1,
                "max": 30,
                "step": 1,
                "description": "Maximum number of tool calling iterations to make in a single researcher step."
            }
        }
    )
    # 模型配置
    summarization_model: str = Field(
        default="openai:gpt-4.1-mini",
        metadata={
            "x_oap_ui_config": {
                "type": "text",
                "default": "openai:gpt-4.1-mini",
                "description": "Model for summarizing research results from Tavily search results"
            }
        }
    )
    summarization_model_max_tokens: int = Field(
        default=8192,
        metadata={
            "x_oap_ui_config": {
                "type": "number",
                "default": 8192,
                "description": "Maximum output tokens for summarization model"
            }
        }
    )
    max_content_length: int = Field(
        default=50000,
        metadata={
            "x_oap_ui_config": {
                "type": "number",
                "default": 50000,
                "min": 1000,
                "max": 200000,
                "description": "Maximum character length for webpage content before summarization"
            }
        }
    )
    research_model: str = Field(
        default="openai:gpt-4.1",
        metadata={
            "x_oap_ui_config": {
                "type": "text",
                "default": "openai:gpt-4.1",
                "description": "Model for conducting research. NOTE: Make sure your Researcher Model supports the selected search API."
            }
        }
    )
    research_model_max_tokens: int = Field(
        default=10000,
        metadata={
            "x_oap_ui_config": {
                "type": "number",
                "default": 10000,
                "description": "Maximum output tokens for research model"
            }
        }
    )
    compression_model: str = Field(
        default="openai:gpt-4.1",
        metadata={
            "x_oap_ui_config": {
                "type": "text",
                "default": "openai:gpt-4.1",
                "description": "Model for compressing research findings from sub-agents. NOTE: Make sure your Compression Model supports the selected search API."
            }
        }
    )
    compression_model_max_tokens: int = Field(
        default=8192,
        metadata={
            "x_oap_ui_config": {
                "type": "number",
                "default": 8192,
                "description": "Maximum output tokens for compression model"
            }
        }
    )
    compression_max_output_tokens: int = Field(default=8192, ge=1)
    compression_max_attempts: int = Field(default=3, ge=1, le=4)
    # 默认保留旧行为；本地可通过环境变量启用紧凑格式和估算预算。
    compression_context_format: Literal["readable", "compact"] = "readable"
    compression_input_token_budget: Optional[int] = Field(default=None, ge=1)
    # 记忆默认关闭；启用后只为具备服务端认证或显式本地身份的用户读写。
    memory_enabled: bool = False
    final_report_model: str = Field(
        default="openai:gpt-4.1",
        metadata={
            "x_oap_ui_config": {
                "type": "text",
                "default": "openai:gpt-4.1",
                "description": "Model for writing the final report from all research findings"
            }
        }
    )
    final_report_model_max_tokens: int = Field(
        default=10000,
        metadata={
            "x_oap_ui_config": {
                "type": "number",
                "default": 10000,
                "description": "Maximum output tokens for final report model"
            }
        }
    )
    # MCP 服务器配置
    mcp_servers: List[MCPServerConfig] = Field(
        default_factory=list, description="多 MCP 服务配置；新格式 URL 是完整 endpoint，工具默认不授权",
    )
    mcp_discovery_timeout_seconds: float = Field(default=10.0, gt=0)
    mcp_discovery_strict: bool = Field(
        default=False, description="发现有错误时终止；关闭则记录状态并保留健康服务的工具",
    )
    mcp_config: Optional[MCPConfig] = Field(
        default=None,
        optional=True,
        metadata={
            "x_oap_ui_config": {
                "type": "mcp",
                "description": "MCP server configuration"
            }
        }
    )
    mcp_prompt: Optional[str] = Field(
        default=None,
        optional=True,
        metadata={
            "x_oap_ui_config": {
                "type": "text",
                "description": "Any additional instructions to pass along to the Agent regarding the MCP tools that are available to it."
            }
        }
    )


    @field_validator("source_allowed_domains")
    @classmethod
    def validate_source_policy(cls, domains):
        """来源白名单是服务端策略，不能把路径或伪装域名当作授权 host。"""
        return validate_source_domains(domains)

    @classmethod
    def from_runnable_config(
        cls, config: Optional[RunnableConfig] = None
    ) -> "Configuration":
        """根据 RunnableConfig 创建 Configuration 实例。"""
        configurable = config.get("configurable", {}) if config else {}
        field_names = list(cls.model_fields.keys())
        values: dict[str, Any] = {
            field_name: os.environ.get(field_name.upper(), configurable.get(field_name))
            for field_name in field_names
        }
        # 环境变量只能携带字符串，新格式服务列表显式以 JSON 数组解析。
        for field in ("mcp_servers", "source_allowed_domains"):
            if isinstance(values.get(field), str):
                try:
                    values[field] = json.loads(values[field])
                except ValueError:
                    raise ValueError(f"{field.upper()} must be a JSON array") from None
        return cls(**{k: v for k, v in values.items() if v is not None})

    class Config:
        """Pydantic 配置。"""
        
        arbitrary_types_allowed = True
