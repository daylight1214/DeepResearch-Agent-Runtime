"""旧 utils 导入兼容入口；实际实现按职责迁至独立模块。

保留原依赖命名空间供历史基线 AST 重放。新代码请直接导入职责模块；
这里的函数和工具均为同一对象别名，没有第二套实现。
测试替换依赖时，应 patch 函数实际定义的模块。
"""

# 以下原有依赖仅用于旧实验兼容，不再在这里编写业务逻辑。
import asyncio
import logging
import os
import warnings
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Dict, List, Literal, Optional
import aiohttp
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    MessageLikeRepresentation,
    filter_messages,
)
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import (
    BaseTool,
    InjectedToolArg,
    StructuredTool,
    ToolException,
    tool,
)
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.config import get_store
from mcp import McpError
from tavily import AsyncTavilyClient
from open_deep_research.configuration import Configuration, SearchAPI
from open_deep_research.prompts import summarize_webpage_prompt
from open_deep_research.state import ResearchComplete, Summary
from open_deep_research.structured_output import with_validated_structured_output
from open_deep_research.model_options import model_options
from open_deep_research.runtime.mcp.manager import MCPManager
from open_deep_research.source_policy import is_allowed_source_url

# 显式转出旧入口，兼容历史调用方。
from open_deep_research.runtime.tools.search import (
    TAVILY_SEARCH_DESCRIPTION,
    tavily_search,
    tavily_search_async,
    summarize_webpage,
    get_search_tool,
    anthropic_websearch_called,
    openai_websearch_called,
    get_tavily_api_key,
)

from open_deep_research.runtime.tools.catalog import (
    think_tool,
    get_all_tools,
)

from open_deep_research.runtime.mcp.auth import (
    get_mcp_access_token,
    get_tokens,
    set_tokens,
    fetch_tokens,
    wrap_mcp_authenticate_tool,
)

from open_deep_research.runtime.mcp.loader import (
    load_mcp_tools,
)

from open_deep_research.model_utils import (
    is_token_limit_exceeded,
    _check_openai_token_limit,
    _check_anthropic_token_limit,
    _check_gemini_token_limit,
    MODEL_TOKEN_LIMITS,
    get_model_token_limit,
    get_config_value,
    get_api_key_for_model,
)

from open_deep_research.message_utils import (
    get_notes_from_tool_calls,
    remove_up_to_last_ai_message,
    get_today_str,
)
