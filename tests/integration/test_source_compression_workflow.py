"""验收来源和完整压缩在真实节点的接入，不调用外部服务。"""

import asyncio

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableLambda

from open_deep_research import deep_researcher as workflow
from open_deep_research.runtime.tools import search as search_tools
from open_deep_research.runtime.context import CompressionIncompleteError


URLS = ["https://docs.python.org/3.11/library/asyncio-task.html", "https://docs.python.org/3.11/library/asyncio-exceptions.html"]
POLICY = {"configurable": {"source_allowed_domains": ["docs.python.org"], "source_min_citations": 2,
                            "report_max_cjk_chars": 500, "report_max_revisions": 1}}
VALID = "这是有来源的完整说明。[任务](" + URLS[0] + ") [异常](" + URLS[1] + ")"


def test_source_filter_runs_before_summarization_and_keeps_artifact(monkeypatch):
    """恶意后缀域和第三方结果不能进入摘要，真实来源另存 artifact。"""
    async def search(queries, **kwargs):
        return [{"query": queries[0], "results": [
            {"url": URLS[0], "title": "allowed", "content": "evidence", "raw_content": None},
            {"url": "https://docs.python.org.evil.test/private", "title": "forbidden", "content": "bad", "raw_content": None},
        ]}]
    monkeypatch.setattr(search_tools, "tavily_search_async", search)
    monkeypatch.setattr(search_tools, "init_chat_model", lambda **kwargs: object())
    monkeypatch.setattr(search_tools, "with_validated_structured_output", lambda *args, **kwargs: object())
    result = asyncio.run(search_tools.tavily_search.ainvoke(
        {"type": "tool_call", "name": "tavily_search", "id": "sources", "args": {"queries": ["q"]}}, POLICY,
    ))
    assert result.artifact["sources"] == [{"url": URLS[0], "title": "allowed"}]
    assert "forbidden" not in result.content


def test_search_sends_domain_filter_to_provider(monkeypatch):
    """除后置检查外，请求本身也必须带 include_domains，减少无效查询。"""
    observed = []
    class Client:
        async def search(self, query, **kwargs):
            observed.append(kwargs)
            return {"query": query, "results": []}
    monkeypatch.setattr(search_tools, "AsyncTavilyClient", lambda **kwargs: Client())
    asyncio.run(search_tools.tavily_search_async(["q"], config=POLICY))
    assert observed[0]["include_domains"] == ["docs.python.org"]


def test_compression_failure_escapes_supervisor_fallback(monkeypatch):
    """不能让旧 Supervisor 的宽泛异常兜底吞掉不完整压缩。"""
    async def fail(_):
        raise CompressionIncompleteError(reason="truncated", attempts=3, output_tokens_budget=8192)
    monkeypatch.setattr(workflow, "researcher_subgraph", RunnableLambda(fail))
    state = {"supervisor_messages": [AIMessage(content="", tool_calls=[
        {"name": "ConductResearch", "args": {"research_topic": "fixture"}, "id": "r"},
    ])], "research_iterations": 1}
    with pytest.raises(CompressionIncompleteError):
        asyncio.run(workflow.supervisor_tools(state, {}))


def test_sources_propagate_from_researcher_to_supervisor(monkeypatch):
    """最终报告需要独立来源账本，不能只从模型摘要猜引用是否真实。"""
    monkeypatch.setattr(workflow, "researcher_subgraph", RunnableLambda(lambda _: {
        "compressed_research": "notes", "raw_notes": ["raw"], "source_urls": URLS,
    }))
    state = {"supervisor_messages": [AIMessage(content="", tool_calls=[
        {"name": "ConductResearch", "args": {"research_topic": "fixture"}, "id": "r"},
    ])], "research_iterations": 1}
    command = asyncio.run(workflow.supervisor_tools(state, {}))
    assert command.update["source_urls"] == URLS


def test_final_report_rewrites_invalid_sources_but_preserves_real_evidence(monkeypatch):
    """首次引用未检索第三方链接，第二次合法后才能成功返回。"""
    calls = []
    def writer(_):
        calls.append(1)
        return AIMessage(content="bad https://evil.test/fake" if len(calls) == 1 else VALID,
                         response_metadata={"finish_reason": "stop"})
    monkeypatch.setattr(workflow, "configurable_model", RunnableLambda(writer))
    result = asyncio.run(workflow.final_report_generation({"notes": ["facts"], "source_urls": URLS}, POLICY))
    assert len(calls) == 2 and result["final_report"] == VALID


def test_final_report_rejects_unretrieved_urls_after_bounded_revisions(monkeypatch):
    """域名合法不等于有证据：未检索的新路径不能用于凑足引用数。"""
    calls = []
    def writer(_):
        calls.append(1)
        return AIMessage(content="https://docs.python.org/unretrieved", response_metadata={"finish_reason": "stop"})
    monkeypatch.setattr(workflow, "configurable_model", RunnableLambda(writer))
    with pytest.raises(workflow.ReportValidationError):
        asyncio.run(workflow.final_report_generation({"notes": ["facts"], "source_urls": URLS}, POLICY))
    assert len(calls) == 2


def test_insufficient_evidence_fails_before_report_model_call(monkeypatch):
    """缺真实来源时提前停止，不能靠反复写作编造证据。"""
    def forbidden(_):
        raise AssertionError("Writer must not run")
    monkeypatch.setattr(workflow, "configurable_model", RunnableLambda(forbidden))
    with pytest.raises(workflow.ReportValidationError, match="insufficient_retrieved_sources"):
        asyncio.run(workflow.final_report_generation({"notes": [], "source_urls": []}, POLICY))


def test_compression_node_preserves_source_ledger_and_does_not_mutate_history(monkeypatch):
    """实际压缩节点从 artifact 取来源，完成后输出预算元数据。"""
    message = ToolMessage(content="evidence", tool_call_id="s", name="tavily_search", artifact={"sources": [{"url": u} for u in URLS]})
    history = [message]
    monkeypatch.setattr(workflow, "configurable_model", RunnableLambda(lambda _: AIMessage(content="compact", response_metadata={"finish_reason": "stop"})))
    result = asyncio.run(workflow.compress_research({"researcher_messages": history}, POLICY))
    assert result["source_urls"] == URLS and result["compression_attempts"] == 1
    assert history == [message]


@pytest.mark.parametrize("content,reason,code", [
    ("长" * 501, "stop", "report_too_long"),
    (VALID, "length", "report_truncated"),
])
def test_report_length_and_truncation_are_bounded_failures(monkeypatch, content, reason, code):
    """不能靠剪正文通过字数限制，也不能交付带 length 标记的半篇报告。"""
    calls = []
    def writer(_):
        calls.append(1)
        return AIMessage(content=content, response_metadata={"finish_reason": reason})
    monkeypatch.setattr(workflow, "configurable_model", RunnableLambda(writer))
    with pytest.raises(workflow.ReportValidationError) as caught:
        asyncio.run(workflow.final_report_generation({"notes": ["facts"], "source_urls": URLS}, POLICY))
    assert code in caught.value.error_codes and len(calls) == 2


def test_source_domains_environment_configuration_is_validated(monkeypatch):
    """来源策略真正接入配置入口；JSON 列表和非法 host 不能绕过纯函数校验。"""
    from open_deep_research.configuration import Configuration
    monkeypatch.setenv("SOURCE_ALLOWED_DOMAINS", '["DOCS.PYTHON.ORG"]')
    assert Configuration.from_runnable_config().source_allowed_domains == ["docs.python.org"]
    monkeypatch.setenv("SOURCE_ALLOWED_DOMAINS", '["https://docs.python.org/path"]')
    with pytest.raises(ValueError):
        Configuration.from_runnable_config()
