"""固定资料基线的测量契约：重复历史不增事实，计数不泄露正文。"""

import pytest
import asyncio
import hashlib
import sys
from langchain_core.messages import AIMessage, ToolMessage

from scripts.benchmark_context_baseline import build_history, input_profile, load_corpus
from open_deep_research.source_policy import source_urls_from_messages
from scripts.analyze_context_baseline import contains_tool_protocol, stage_totals, validate_review
from scripts.probe_asyncio_semantics import probes


def test_repetition_preserves_facts_sources_and_tool_protocol():
    """控制实验只改变冗余度；每次工具请求都有且仅有对应的成功响应。"""
    corpus = load_corpus()
    histories = [build_history(corpus, n) for n in [1, 4]]
    for history in histories:
        calls = {c["id"] for m in history if isinstance(m, AIMessage) for c in m.tool_calls}
        results = [m for m in history if isinstance(m, ToolMessage)]
        assert len(calls) == len(results) and calls == {m.tool_call_id for m in results}
        assert {fid for m in results for fid in m.artifact["fact_ids"]} == {f["id"] for f in corpus["facts"]}
        assert source_urls_from_messages(history) == corpus["source_urls"]
    compact, repeated = map(input_profile, histories)
    assert compact["repeated_tool_utf8_bytes"] == 0
    assert repeated["repeated_tool_byte_fraction"] == .75
    assert repeated["tool_content_utf8_bytes"] == 4 * compact["tool_content_utf8_bytes"]


@pytest.mark.parametrize("value", [0, -1, True, "4"])
def test_invalid_repetition_is_rejected(value):
    """错误参数不应悄悄生成不同规模的实验。"""
    with pytest.raises(ValueError):
        build_history(load_corpus(), value)


def test_profile_contains_counts_without_raw_content():
    """合成 canary 只用于验证观测器不会把消息正文写进测量结果。"""
    canary = "SYNTHETIC_PRIVATE_TEXT_NOT_REAL_SECRET"
    profile = input_profile([ToolMessage(content=canary, tool_call_id="one"),
                             ToolMessage(content=canary, tool_call_id="two")])
    assert canary not in str(profile)
    assert profile["repeated_tool_utf8_bytes"] == len(canary.encode())
    assert "tokens" not in profile  # 字节计数不能被标成提供方 Token。


def test_usage_aggregation_discloses_missing_calls():
    """不能把没有 usage 的请求当成零用量并声称统计完整。"""
    calls = [{"node": "researcher", "usage": {"input_tokens": 11, "output_tokens": 7}},
             {"node": "researcher", "usage": None}]
    measured = stage_totals(calls)["researcher"]
    assert measured["observed_input_tokens"] == 11 and measured["usage_missing"] == 1
    assert measured["mean_observed_input_tokens"] == 11


def test_dsml_marker_is_only_an_output_shape_signal():
    """检测真实观测形态；普通讨论DSML的文字不能仅凭关键词判为协议输出。"""
    assert contains_tool_protocol('<｜｜DSML｜｜ calls><｜｜DSML｜｜ invoke name="tool">')
    assert not contains_tool_protocol("这份笔记解释 DSML 协议和取消行为")


@pytest.mark.parametrize("problem", ["report_hash", "notes_hash", "missing_criterion"])
def test_review_must_bind_complete_criteria_and_exact_outputs(problem):
    """拒绝错配产物或漏评分项；不会以问题编号出现次数代替事实支持度。"""
    review = {"report_sha256": hashlib.sha256(b"report").hexdigest(),
              "compressed_sha256": hashlib.sha256(b"notes").hexdigest(),
              "report_facts": {"K1": {"status": "supported", "citation_supported": True}},
              "note_facts": {"K1": "supported"}}
    if problem == "report_hash":
        review["report_sha256"] = "wrong"
    elif problem == "notes_hash":
        review["compressed_sha256"] = "wrong"
    else:
        review["report_facts"] = {}
    with pytest.raises(ValueError):
        validate_review(review, [{"id": "K1"}], "report", "notes")


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Python 3.11 专项语义探针")
def test_python_cancellation_semantics_match_fixed_evidence():
    """实际运行事件循环核对证据关键行为；事件门替代容易受平台影响的毫秒断言。"""
    async def bounded():
        return await asyncio.wait_for(probes(), 5)
    assert asyncio.run(bounded())["passed"]
