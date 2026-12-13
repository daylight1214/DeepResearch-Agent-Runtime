"""验证实验器调用实际节点且回调真实传播；模型回复固定，不冒充联网结果。"""

import asyncio
import json

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from scripts.benchmark_context_baseline import load_corpus, run_trial
from open_deep_research import deep_researcher as workflow


class FixtureModel(FakeMessagesListChatModel):
    """复用真实 BaseChatModel 回调，只替换回复与工具绑定。"""
    def bind_tools(self, tools, **kwargs):
        """模型决策不执行工具；Schema 绑定在此固定模型中无需远端实现。"""
        return self


def test_three_actual_nodes_emit_stage_usage_and_restore_loader(monkeypatch, tmp_path):
    """三节点真实调用、实际回调、来源校验都通过后，才报告工程完成。"""
    corpus = load_corpus()
    report = "Q1 取消被等待任务。Q2 清理可能超时。Q3 到期取消当前任务。" + " ".join(corpus["source_urls"])
    messages = [AIMessage(content=text, response_metadata={"finish_reason": "stop"},
                          usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15})
                for text in ["ready", "完整笔记", report]]
    monkeypatch.setattr(workflow, "configurable_model", FixtureModel(responses=messages))
    original = workflow.get_all_tools
    result = asyncio.run(run_trial(corpus, "compact", 0, tmp_path / "run"))
    assert result["engineering_passed"] and result["usage_missing"] == 0
    assert [c["node"] for c in result["model_calls"]] == ["researcher", "compress_research", "final_report_generation"]
    assert all(c["input_profile"]["messages"] > 0 for c in result["model_calls"])
    assert workflow.get_all_tools is original
    # 工程检查通过不自动填事实分；这份夹具报告故意没有覆盖所有问题。
    assert result["semantic_review"] == "pending_manual_review"
    assert json.loads((tmp_path / "run/evidence.json").read_text(encoding="utf-8"))["engineering_passed"]


def test_failed_probe_is_recorded_and_loader_restored(monkeypatch, tmp_path):
    """真实节点失败仍留下类型证据，finally 恢复全局接入点，不影响后续运行。"""
    class FailingModel:
        def bind_tools(self, _):
            raise RuntimeError("SYNTHETIC_FAILURE_TEXT")
    monkeypatch.setattr(workflow, "configurable_model", FailingModel())
    original = workflow.get_all_tools
    result = asyncio.run(run_trial(load_corpus(), "compact", 0, tmp_path / "failed"))
    assert not result["engineering_passed"] and result["error_type"] == "RuntimeError"
    assert "SYNTHETIC_FAILURE_TEXT" not in str(result)
    assert workflow.get_all_tools is original
