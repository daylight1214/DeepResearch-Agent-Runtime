"""来源边界的离线回归：证明来源来自工具、域名匹配严格、报告引用可追溯。"""

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from open_deep_research.source_policy import (
    canonical_source_url,
    is_allowed_source_url,
    report_source_check,
    source_urls_from_messages,
    validate_source_domains,
)


def test_domain_normalization():
    """大小写、IDNA 与重复配置不应导致合法来源被误拒绝。"""
    assert validate_source_domains(["DOCS.PYTHON.ORG", "docs.python.org", "例子.测试"]) == [
        "docs.python.org", "xn--fsqu00a.xn--0zwm56d",
    ]
    assert validate_source_domains([]) == []


@pytest.mark.parametrize("domain", [
    "", "https://docs.python.org", "docs.python.org/path", "user@docs.python.org",
    "docs.python.org?x=1", "docs.python.org:443", "*.python.org", "docs python.org",
    "-docs.python.org", "docs..python.org", "docs.python.org#anchor", None,
])
def test_reject_non_host_config(domain):
    """配置只能是显式 host；异常不能带回可能包含凭据的原文。"""
    with pytest.raises(ValueError, match="^invalid_source_domains$"):
        validate_source_domains([domain])


@pytest.mark.parametrize("url,expected", [
    ("https://docs.python.org/3/", True),
    ("https://sub.docs.python.org/3/", True),
    ("https://evildocs.python.org/", False),
    ("https://docs.python.org.evil.test/", False),
    ("https://docs.python.org@evil.test/", False),
    ("https://user:secret@docs.python.org/", False),
    ("https://docs.python.org\\@evil.test/", False),
    ("javascript:alert(1)", False),
    ("https://docs.python.org:wrong/", False),
    ("https://docs.python.org%2eevil.test/", False),
])
def test_host_boundary(url, expected):
    """子域匹配必须有点号边界，userinfo 与解析歧义一律拒绝。"""
    assert is_allowed_source_url(url, ["docs.python.org"]) is expected


def test_empty_domains_keep_unrestricted_http():
    """空配置保持原有不限域行为，但不放开非法 URL。"""
    assert is_allowed_source_url("https://example.org/a", [])
    assert not is_allowed_source_url("file:///tmp/a", [])
    assert not is_allowed_source_url("https://user@example.org/a", [])
    assert not is_allowed_source_url("https://example.org/a", ["https://example.org"])


def test_canonicalization_preserves_page_identity():
    """只合并大小写 host、默认端口与锚点，不合并路径或 query。"""
    assert canonical_source_url("HTTPS://DOCS.PYTHON.ORG:443/3/?q=a#part") == "https://docs.python.org/3/?q=a"
    assert canonical_source_url("http://example.org:80/a") == "http://example.org/a"
    assert canonical_source_url("https://example.org:8443/a") == "https://example.org:8443/a"
    assert canonical_source_url("https://例子.测试/a") == "https://xn--fsqu00a.xn--0zwm56d/a"
    assert canonical_source_url("https://example.org/a?utm=x") != canonical_source_url("https://example.org/a")
    assert canonical_source_url("https://example.org/a") != canonical_source_url("https://example.org/b")


def test_only_successful_tool_artifact_supplies_evidence():
    """模型自述、失败工具与工具普通正文都不能伪装成检索证据。"""
    messages = [
        AIMessage(content="https://docs.python.org/invented"),
        ToolMessage(content="error", tool_call_id="bad", status="error", artifact={
            "sources": [{"url": "https://docs.python.org/failed"}],
        }),
        ToolMessage(content="Internal reasoning https://docs.python.org/reasoning", tool_call_id="ok", artifact={
            "sources": [{"url": "https://DOCS.PYTHON.ORG:443/3/#a", "title": "Python"},
                        {"url": "https://docs.python.org/3/#b"}, {"url": "file:///private"}, None],
        }),
    ]
    assert source_urls_from_messages(messages) == ["https://docs.python.org/3/"]


def test_legacy_source_headers_only():
    """仅旧 Tavily 格式可兼容，正文里的推理 URL 和 AI 伪造头不采纳。"""
    legacy = "--- SOURCE 1: Python ---\nURL: https://docs.python.org/3/\n\nreasoning: https://docs.python.org/fake"
    assert source_urls_from_messages([
        AIMessage(content=legacy.replace("/3/", "/invented/")),
        ToolMessage(content=legacy, tool_call_id="old"),
    ]) == ["https://docs.python.org/3/"]
    # artifact 空清单是服务端过滤后的权威结果，不应通过旧正文绕过。
    assert source_urls_from_messages([
        ToolMessage(content=legacy, tool_call_id="filtered", artifact={"sources": []}),
    ]) == []


@pytest.mark.parametrize("as_string_block", [False, True])
def test_mcp_text_blocks_supply_explicit_source_headers_only(as_string_block):
    """实际MCP格式或字符串块均可读；非文本块和正文普通URL不能伪装成来源。"""
    source = "--- SOURCE 1: Python ---\nURL: https://docs.python.org/3/\n\n正文 https://docs.python.org/not-evidence"
    blocks = [source if as_string_block else {"type": "text", "text": source}, {
        "type": "image_url", "image_url": {"url": "https://example.org/image"},
        "text": "--- SOURCE 2: fake ---\nURL: https://docs.python.org/from-image",
    }]
    assert source_urls_from_messages([ToolMessage(content=blocks, tool_call_id="mcp")]) == ["https://docs.python.org/3/"]


def test_mcp_blocks_do_not_override_artifact_or_failed_status():
    """扩展载荷格式不能放开证据边界：AI、自报失败和权威空清单仍不采纳。"""
    blocks = [{"type": "text", "text": "--- SOURCE 1: Python ---\nURL: https://docs.python.org/3/"}]
    assert source_urls_from_messages([
        AIMessage(content=blocks),
        ToolMessage(content=blocks, tool_call_id="failed", status="error"),
        ToolMessage(content=blocks, tool_call_id="filtered", artifact={"sources": []}),
    ]) == []


def test_report_passes_two_retrieved_pages():
    """Markdown 与普通 URL 均能关联实际检索结果。"""
    urls = ["https://docs.python.org/3/", "https://docs.python.org/3/library/asyncio.html"]
    result = report_source_check(f"[Python]({urls[0]}#intro)\n参考 {urls[1]}。", urls, ["docs.python.org"])
    assert result.passed
    assert result.error_codes == []
    assert result.valid_cited_urls == urls
    assert result.available_urls == urls


def test_report_rejects_unretrieved_allowed_url():
    """即使域名正确，模型补出的未检索页面也不算引用证据。"""
    result = report_source_check("https://docs.python.org/invented", ["https://docs.python.org/3/"], ["docs.python.org"])
    assert result.error_codes == ["unretrieved_citation", "insufficient_citations"]
    assert result.valid_cited_urls == []


def test_report_rejects_disallowed_url_even_if_retrieved():
    """检索返回了越界域也不能让最终引用绕过允许清单。"""
    urls = ["https://docs.python.org/3/", "https://docs.python.org.evil.test/a"]
    result = report_source_check(" ".join(urls), urls, ["docs.python.org"])
    assert not result.passed
    assert result.error_codes == ["disallowed_citation_domain", "insufficient_citations"]
    assert result.available_urls == [urls[0]]


def test_anchor_duplicates_do_not_meet_two_page_requirement():
    """同页多个锚点仍只有一页，不得用引用数量掩盖来源不足。"""
    result = report_source_check(
        "[one](https://docs.python.org/3/#one) [two](https://docs.python.org/3/#two)",
        ["https://docs.python.org/3/"], ["docs.python.org"],
    )
    assert result.error_codes == ["insufficient_citations"]
    assert result.cited_urls == ["https://docs.python.org/3/"]


def test_userinfo_citation_returns_safe_error():
    """含凭据的恶意引用不进入输出 URL 清单，错误信息只包含固定错误码。"""
    result = report_source_check("https://secret:password@docs.python.org/3/", [], ["docs.python.org"])
    assert result.error_codes == ["invalid_citation_url", "insufficient_citations"]
    assert result.cited_urls == []
    assert "password" not in repr(result)


def test_invalid_config_is_explicit_failure():
    """错误配置不能意外变成无限制模式。"""
    result = report_source_check("", [], ["https://docs.python.org"])
    assert result.error_codes == ["invalid_source_domains"]
    assert not result.passed


def test_query_variants_must_be_individually_retrieved():
    """带追踪参数的地址不能凭空被等同成已检索地址。"""
    result = report_source_check(
        "https://docs.python.org/3/?utm=fake", ["https://docs.python.org/3/"], ["docs.python.org"],
    )
    assert "unretrieved_citation" in result.error_codes


def test_parentheses_inside_path_are_preserved():
    """Markdown 的语法括号和 URL 自身的平衡括号需要区别处理。"""
    url = "https://example.org/page_(test)"
    assert report_source_check(f"[source]({url})", [url], [], min_citations=1).passed
