"""搜索与网页摘要：选择提供方、约束搜索预算并保留来源证据。

由 catalog 组装给工作流使用；网页摘要依赖模型配置和日期辅助函数。"""

import asyncio
import logging
import os
from typing import Annotated, List, Literal
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import InjectedToolArg, tool
from tavily import AsyncTavilyClient
from open_deep_research.configuration import Configuration, SearchAPI
from open_deep_research.prompts import summarize_webpage_prompt
from open_deep_research.state import Summary
from open_deep_research.structured_output import with_validated_structured_output
from open_deep_research.model_options import model_options
from open_deep_research.source_policy import is_allowed_source_url
from open_deep_research.model_utils import get_api_key_for_model
from open_deep_research.message_utils import get_today_str


TAVILY_SEARCH_DESCRIPTION = (
    "A search engine optimized for comprehensive, accurate, and trusted results. "
    "Useful for when you need to answer questions about current events."
)


@tool(description=TAVILY_SEARCH_DESCRIPTION, response_format="content_and_artifact")
async def tavily_search(
    queries: List[str],
    max_results: Annotated[int, InjectedToolArg] = 5,
    topic: Annotated[Literal["general", "news", "finance"], InjectedToolArg] = "general",
    config: RunnableConfig = None
) -> tuple[str, dict]:
    """从 Tavily 搜索 API 获取并总结搜索结果。

    Args:
        queries: 要执行的搜索查询列表
        max_results: 每个查询最多返回的结果数
        topic: 搜索结果的主题筛选条件（general、news 或 finance）
        config: 运行时配置，包含 API 密钥和模型设置

    Returns:
        模型可读正文和供程序独立校验的真实来源 artifact。
    """
    # 预算须在执行前约束，不能只靠提示词要求模型“少搜一点”。
    configurable = Configuration.from_runnable_config(config)
    requested_queries = len(queries)
    if configurable.search_max_queries_per_call is not None:
        queries = queries[:configurable.search_max_queries_per_call]
    if configurable.search_max_results_per_query is not None:
        max_results = min(max_results, configurable.search_max_results_per_query)
    # 步骤 1：异步执行搜索查询
    search_results = await tavily_search_async(
        queries,
        max_results=max_results,
        topic=topic,
        include_raw_content=True,
        config=config
    )

    # 步骤 2：按 URL 去重，避免重复处理相同内容
    unique_results = {}
    for response in search_results:
        for result in response['results']:
            url = result['url']
            # 搜索服务的过滤不是唯一信任边界；返回后再用解析后的 host 校验。
            if not is_allowed_source_url(url, configurable.source_allowed_domains):
                continue
            if url not in unique_results:
                unique_results[url] = {**result, "query": response['query']}

    # 步骤 3：根据配置设置摘要模型
    configurable = Configuration.from_runnable_config(config)

    # 字符数上限，确保不超出模型 token 限制（可配置）
    max_char_to_include = configurable.max_content_length

    # 初始化摘要模型并设置重试逻辑
    model_api_key = get_api_key_for_model(configurable.summarization_model, config)
    summarization_model = with_validated_structured_output(
        init_chat_model(
            **model_options(configurable.summarization_model, configurable.deepseek_thinking_enabled),
            model=configurable.summarization_model,
            max_tokens=configurable.summarization_model_max_tokens,
            api_key=model_api_key,
            tags=["langsmith:nostream"],
        ),
        Summary,
        max_attempts=configurable.max_structured_output_retries,
    )

    # 步骤 4：创建摘要任务（跳过空内容）
    async def noop():
        """处理不含原始内容的结果时使用的空操作函数。"""
        return None

    summarization_tasks = [
        noop() if not result.get("raw_content")
        else summarize_webpage(
            summarization_model,
            result['raw_content'][:max_char_to_include]
        )
        for result in unique_results.values()
    ]

    # 步骤 5：并行执行所有摘要任务
    summaries = await asyncio.gather(*summarization_tasks)

    # 步骤 6：将结果与摘要合并
    summarized_results = {
        url: {
            'title': result['title'],
            'content': result['content'] if summary is None else summary
        }
        for url, result, summary in zip(
            unique_results.keys(),
            unique_results.values(),
            summaries
        )
    }

    # 步骤 7：格式化最终输出
    if not summarized_results:
        return ("No results satisfy the configured source policy; revise the query or explicitly change the policy.", {"sources": []})

    formatted_output = "Search results: \n\n"
    if len(queries) < requested_queries:
        # 明确告知本轮只执行预算允许的子集，不把被截断查询冒充已完成。
        formatted_output += f"Query budget: executed {len(queries)} of {requested_queries} requested queries.\n"
    for i, (url, result) in enumerate(summarized_results.items()):
        formatted_output += f"\n\n--- SOURCE {i+1}: {result['title']} ---\n"
        formatted_output += f"URL: {url}\n\n"
        formatted_output += f"SUMMARY:\n{result['content']}\n\n"
        formatted_output += "\n\n" + "-" * 80 + "\n"

    return formatted_output, {"sources": [{"url": url, "title": result['title']} for url, result in summarized_results.items()]}


async def tavily_search_async(
    search_queries,
    max_results: int = 5,
    topic: Literal["general", "news", "finance"] = "general",
    include_raw_content: bool = True,
    config: RunnableConfig = None
):
    """异步执行多个 Tavily 搜索查询。

    Args:
        search_queries: 要执行的搜索查询字符串列表
        max_results: 每个查询最多返回的结果数
        topic: 用于筛选结果的主题类别
        include_raw_content: 是否包含完整网页内容
        config: 用于访问 API 密钥的运行时配置

    Returns:
        Tavily API 返回的搜索结果字典列表
    """
    # 使用配置中的 API 密钥初始化 Tavily 客户端
    tavily_client = AsyncTavilyClient(api_key=get_tavily_api_key(config))
    source_policy = Configuration.from_runnable_config(config).source_allowed_domains

    # 创建搜索任务以便并行执行
    search_tasks = [
        tavily_client.search(
            query,
            max_results=max_results,
            include_raw_content=include_raw_content,
            topic=topic,
            **({"include_domains": source_policy} if source_policy else {}),
        )
        for query in search_queries
    ]

    # 并行执行所有搜索查询并返回结果
    search_results = await asyncio.gather(*search_tasks)
    return search_results


async def summarize_webpage(model: BaseChatModel, webpage_content: str) -> str:
    """使用 AI 模型总结网页内容，并设置超时保护。

    Args:
        model: 配置用于摘要的聊天模型
        webpage_content: 要总结的原始网页内容

    Returns:
        格式化后的摘要和关键摘录；如果摘要失败，则返回原始内容
    """
    try:
        # 创建包含当前日期上下文的提示
        prompt_content = summarize_webpage_prompt.format(
            webpage_content=webpage_content,
            date=get_today_str()
        )

        # 执行摘要并设置超时，避免任务一直挂起
        summary = await asyncio.wait_for(
            model.ainvoke([HumanMessage(content=prompt_content)]),
            timeout=60.0              # 摘要超时设为 60 秒
        )

        # 将摘要整理为结构化章节
        formatted_summary = (
            f"<summary>\n{summary.summary}\n</summary>\n\n"
            f"<key_excerpts>\n{summary.key_excerpts}\n</key_excerpts>"
        )

        return formatted_summary

    except asyncio.TimeoutError:
        # 摘要过程超时 - 返回原始内容
        logging.warning("Summarization timed out after 60 seconds, returning original content")
        return webpage_content
    except Exception as e:
        # 摘要过程发生其他错误 - 记录错误并返回原始内容
        logging.warning(f"Summarization failed with error: {str(e)}, returning original content")
        return webpage_content


async def get_search_tool(search_api: SearchAPI):
    """根据指定的 API 提供方配置并返回搜索工具。

    Args:
        search_api: 要使用的搜索 API 提供方（Anthropic、OpenAI、Tavily 或 None）

    Returns:
        为指定提供方配置的搜索工具对象列表
    """
    if search_api == SearchAPI.ANTHROPIC:
        # Anthropic 原生网络搜索及其使用限制
        return [{
            "type": "web_search_20250305",
            "name": "web_search",
            "max_uses": 5
        }]

    elif search_api == SearchAPI.OPENAI:
        # OpenAI 网络搜索预览功能
        return [{"type": "web_search_preview"}]

    elif search_api == SearchAPI.TAVILY:
        # 配置带有元数据的 Tavily 搜索工具
        search_tool = tavily_search
        search_tool.metadata = {
            **(search_tool.metadata or {}),
            "type": "search",
            "name": "web_search"
        }
        return [search_tool]

    elif search_api == SearchAPI.NONE:
        # 未配置搜索功能
        return []

    # 未知搜索 API 类型的默认回退
    return []


def anthropic_websearch_called(response):
    """检测响应中是否使用了 Anthropic 原生网络搜索。

    Args:
        response: Anthropic API 返回的响应对象

    Returns:
        如果调用了网络搜索，则返回 True；否则返回 False
    """
    try:
        # 遍历响应元数据结构
        usage = response.response_metadata.get("usage")
        if not usage:
            return False

        # 检查服务端工具使用信息
        server_tool_use = usage.get("server_tool_use")
        if not server_tool_use:
            return False

        # 查找网络搜索请求数量
        web_search_requests = server_tool_use.get("web_search_requests")
        if web_search_requests is None:
            return False

        # 如果执行了网络搜索请求，则返回 True
        return web_search_requests > 0

    except (AttributeError, TypeError):
        # 处理响应结构不符合预期的情况
        return False


def openai_websearch_called(response):
    """检测响应中是否使用了 OpenAI 网络搜索功能。

    Args:
        response: OpenAI API 返回的响应对象

    Returns:
        如果调用了网络搜索，则返回 True；否则返回 False
    """
    # 检查响应元数据中的工具输出
    tool_outputs = response.additional_kwargs.get("tool_outputs")
    if not tool_outputs:
        return False

    # 在工具输出中查找网络搜索调用
    for tool_output in tool_outputs:
        if tool_output.get("type") == "web_search_call":
            return True

    return False


def get_tavily_api_key(config: RunnableConfig):
    """从环境变量或配置中获取 Tavily API 密钥。"""
    should_get_from_config = os.getenv("GET_API_KEYS_FROM_CONFIG", "false")
    if should_get_from_config.lower() == "true":
        api_keys = config.get("configurable", {}).get("apiKeys", {})
        if not api_keys:
            return None
        return api_keys.get("TAVILY_API_KEY")
    else:
        return os.getenv("TAVILY_API_KEY")
