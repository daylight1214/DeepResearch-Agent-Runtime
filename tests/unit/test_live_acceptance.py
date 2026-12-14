"""收尾验收脚本的关键保护：节选范围、空页拒绝和模型请求上限，无联网。"""

import asyncio
from uuid import uuid4

import pytest

from scripts.run_live_acceptance import AcceptanceEvidence, SectionText


def test_section_parser_keeps_nested_evidence_and_excludes_other_sections():
    """范围外导航/后续章节不能混入资料，子节正文需要保留。"""
    parser = SectionText("target")
    parser.feed('<nav>OUTSIDE</nav><section id="target"><p>' + "实际证据 " * 30
                + '</p><section id="nested">NESTED</section></section><section id="other">AFTER</section>')
    value = parser.text()
    assert "实际证据" in value and "NESTED" in value
    assert "OUTSIDE" not in value and "AFTER" not in value


def test_missing_official_section_is_not_successful_document():
    """站点结构变更或空页应暴露失败，不能用错误页面继续写报告。"""
    parser = SectionText("missing")
    parser.feed("<html><body>not the requested document</body></html>")
    with pytest.raises(ValueError, match="official_document_section_missing"):
        parser.text()


def test_model_call_limit_rejects_before_extra_request():
    """回调必须传播超预算异常，不能让框架忽略后继续发起付费请求。"""
    observer = AcceptanceEvidence(max_calls=1)
    assert observer.raise_error
    async def run():
        await observer.on_chat_model_start({}, [], run_id=uuid4())
        with pytest.raises(RuntimeError, match="acceptance_model_call_budget_exceeded"):
            await observer.on_chat_model_start({}, [], run_id=uuid4())
    asyncio.run(run())
