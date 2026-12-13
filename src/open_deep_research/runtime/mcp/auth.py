"""MCP 认证辅助：沿用上游令牌交换、存储和交互错误包装。

由 loader 调用；不负责多服务发现，也不代表已经完成真实 OAuth 验收。"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
import aiohttp
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool, ToolException, tool
from langgraph.config import get_store
from mcp import McpError


async def get_mcp_access_token(
    supabase_token: str,
    base_mcp_url: str,
) -> Optional[Dict[str, Any]]:
    """通过 OAuth 令牌交换，将 Supabase 令牌换取 MCP 访问令牌。

    Args:
        supabase_token: 有效的 Supabase 身份验证令牌
        base_mcp_url: MCP 服务器的基础 URL

    Returns:
        成功时返回令牌数据字典，失败时返回 None
    """
    try:
        # 准备 OAuth 令牌交换请求数据
        form_data = {
            "client_id": "mcp_default",
            "subject_token": supabase_token,
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
            "resource": base_mcp_url.rstrip("/") + "/mcp",
            "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
        }

        # 执行令牌交换请求
        async with aiohttp.ClientSession() as session:
            token_url = base_mcp_url.rstrip("/") + "/oauth/token"
            headers = {"Content-Type": "application/x-www-form-urlencoded"}

            async with session.post(token_url, headers=headers, data=form_data) as response:
                if response.status == 200:
                    # 已成功获取令牌
                    token_data = await response.json()
                    return token_data
                else:
                    # 记录错误详情以供调试
                    response_text = await response.text()
                    logging.error(f"Token exchange failed: {response_text}")

    except Exception as e:
        logging.error(f"Error during token exchange: {e}")

    return None


async def get_tokens(config: RunnableConfig):
    """获取已存储的身份验证令牌并检查是否过期。

    Args:
        config: 运行时配置，包含线程和用户标识符

    Returns:
        令牌有效且未过期时返回令牌字典，否则返回 None
    """
    store = get_store()

    # 从配置中提取所需标识符
    thread_id = config.get("configurable", {}).get("thread_id")
    if not thread_id:
        return None

    user_id = config.get("metadata", {}).get("owner")
    if not user_id:
        return None

    # 获取已存储的令牌
    tokens = await store.aget((user_id, "tokens"), "data")
    if not tokens:
        return None

    # 检查令牌是否过期
    expires_in = tokens.value.get("expires_in")      # 距离过期的秒数
    created_at = tokens.created_at      # 令牌创建时间
    current_time = datetime.now(timezone.utc)
    expiration_time = created_at + timedelta(seconds=expires_in)

    if current_time > expiration_time:
        # 令牌已过期，清理并返回 None
        await store.adelete((user_id, "tokens"), "data")
        return None

    return tokens.value


async def set_tokens(config: RunnableConfig, tokens: dict[str, Any]):
    """将身份验证令牌存储到配置存储中。

    Args:
        config: 运行时配置，包含线程和用户标识符
        tokens: 要存储的令牌字典
    """
    store = get_store()

    # 从配置中提取所需标识符
    thread_id = config.get("configurable", {}).get("thread_id")
    if not thread_id:
        return

    user_id = config.get("metadata", {}).get("owner")
    if not user_id:
        return

    # 存储令牌
    await store.aput((user_id, "tokens"), "data", tokens)


async def fetch_tokens(config: RunnableConfig) -> dict[str, Any]:
    """获取并刷新 MCP 令牌；如有需要则申请新令牌。

    Args:
        config: 包含身份验证信息的运行时配置

    Returns:
        有效的令牌字典；如果无法获取令牌，则返回 None
    """
    # 首先尝试获取现有的有效令牌
    current_tokens = await get_tokens(config)
    if current_tokens:
        return current_tokens

    # 提取 Supabase 令牌以交换新令牌
    supabase_token = config.get("configurable", {}).get("x-supabase-access-token")
    if not supabase_token:
        return None

    # 提取 MCP 配置
    mcp_config = config.get("configurable", {}).get("mcp_config")
    if not mcp_config or not mcp_config.get("url"):
        return None

    # 将 Supabase 令牌交换为 MCP 令牌
    mcp_tokens = await get_mcp_access_token(supabase_token, mcp_config.get("url"))
    if not mcp_tokens:
        return None

    # 存储并返回新令牌
    await set_tokens(config, mcp_tokens)
    return mcp_tokens


def wrap_mcp_authenticate_tool(tool: StructuredTool) -> StructuredTool:
    """为 MCP 工具封装完整的身份验证和错误处理逻辑。

    Args:
        tool: 要封装的 MCP 结构化工具

    Returns:
        增强后的工具，包含身份验证错误处理
    """
    original_coroutine = tool.coroutine

    async def authentication_wrapper(**kwargs):
        """增强版协程，包含 MCP 错误处理和面向用户的消息。"""

        def _find_mcp_error_in_exception_chain(exc: BaseException) -> McpError | None:
            """在异常链中递归查找 MCP 错误。"""
            if isinstance(exc, McpError):
                return exc

            # 通过检查属性处理 ExceptionGroup（Python 3.11+）
            if hasattr(exc, 'exceptions'):
                for sub_exception in exc.exceptions:
                    if found_error := _find_mcp_error_in_exception_chain(sub_exception):
                        return found_error
            return None

        try:
            # 执行原始工具功能
            return await original_coroutine(**kwargs)

        except BaseException as original_error:
            # 在异常链中查找 MCP 特有错误
            mcp_error = _find_mcp_error_in_exception_chain(original_error)
            if not mcp_error:
                # 不是 MCP 错误，重新抛出原始异常
                raise original_error

            # 处理 MCP 特有错误情况
            error_details = mcp_error.error
            error_code = getattr(error_details, "code", None)
            error_data = getattr(error_details, "data", None) or {}

            # 检查是否需要身份验证或用户交互
            if error_code == -32003:              # 需要用户交互的错误代码
                message_payload = error_data.get("message", {})
                error_message = "Required interaction"

                # 如果有面向用户的消息，则提取该消息
                if isinstance(message_payload, dict):
                    error_message = message_payload.get("text") or error_message

                # 如果提供了 URL，则将其附加以供用户查看
                if url := error_data.get("url"):
                    error_message = f"{error_message} {url}"

                raise ToolException(error_message) from original_error

            # 对于其他 MCP 错误，重新抛出原始异常
            raise original_error

    # 将工具的协程替换为增强版本
    tool.coroutine = authentication_wrapper
    return tool
