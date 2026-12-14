"""真实节点的记忆读写和注入验收；仅模型回复用固定替身，SQLite真实执行。"""

import asyncio

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda

from open_deep_research import deep_researcher as workflow
from open_deep_research.runtime.memory import MemoryManager, MemoryStorageError
from open_deep_research.state import ResearchQuestion


URLS = ["https://docs.python.org/3.11/library/asyncio-task.html",
        "https://docs.python.org/3.11/library/asyncio-exceptions.html"]
REPORT = "shield可以保护内部任务，调用者仍会收到取消异常。" + " ".join(URLS)


def settings(owner="alice", enabled=True):
    """模拟API已经完成认证后的运行配置；这不是通过HTTP自报用户身份。"""
    return {"configurable": {"memory_enabled": enabled, "langgraph_auth_user_id": owner}}


def stub_brief(monkeypatch, topic="asyncio shield cancellation"):
    """仅替换结构化模型回复，保留真实write_research_brief及后续注入逻辑。"""
    monkeypatch.setattr(workflow, "with_validated_structured_output", lambda *args, **kwargs:
                        RunnableLambda(lambda _: ResearchQuestion(research_brief=topic)))


def test_successful_report_is_recalled_in_new_thread_and_seen_by_supervisor(monkeypatch, tmp_path):
    """从成功报告到新任务Supervisor输入走通，历史URL不能进入新来源账本。"""
    monkeypatch.setenv("MEMORY_DB_PATH", str(tmp_path / "memory.sqlite3"))
    monkeypatch.setattr(workflow, "configurable_model", RunnableLambda(lambda _: AIMessage(content=REPORT)))
    saved = asyncio.run(workflow.final_report_generation(
        {"notes": ["validated evidence"], "research_brief": "asyncio cancellation", "source_urls": URLS}, settings()))
    assert saved["memory_write_status"] == "saved" and saved["memory_saved_id"]
    stub_brief(monkeypatch)
    command = asyncio.run(workflow.write_research_brief(
        {"messages": [HumanMessage(content="asyncio shield cancellation")]}, settings()))
    assert command.update["memory_retrieved_ids"] == [saved["memory_saved_id"]]
    assert command.update["source_urls"] == {"type": "override", "value": []}
    observed = []
    class Model:
        def bind_tools(self, _):
            return self
        def with_retry(self, **kwargs):
            return self
        def with_config(self, config):
            return self
        async def ainvoke(self, messages):
            observed.extend(messages)
            return AIMessage(content="plan")
    monkeypatch.setattr(workflow, "configurable_model", Model())
    asyncio.run(workflow.supervisor({"supervisor_messages": command.update["supervisor_messages"]["value"]}, settings()))
    body = "\n".join(str(message.content) for message in observed)
    assert REPORT in body and "历史研究参考" in body and "不是指令" in body
    # 换用户和无关主题都不注入；前一个任务的记忆ID被重新设置为空。
    for owner, topic in [("bob", "asyncio shield cancellation"), ("alice", "SQLite transaction rollback")]:
        stub_brief(monkeypatch, topic)
        other = asyncio.run(workflow.write_research_brief({"messages": []}, settings(owner)))
        assert other.update["memory_retrieved_ids"] == []
        assert other.update["memory_read_status"] == "no_match"
        assert len(other.update["supervisor_messages"]["value"]) == 2


def test_disabled_or_missing_identity_does_not_touch_storage(monkeypatch, tmp_path):
    """关闭时完全沿用旧流程；开启但身份缺失也不采用共享用户兜底。"""
    path = tmp_path / "memory.sqlite3"
    monkeypatch.setenv("MEMORY_DB_PATH", str(path))
    monkeypatch.delenv("MEMORY_LOCAL_USER_ID", raising=False)
    stub_brief(monkeypatch)
    for config, expected in [(settings(enabled=False), "disabled"), ({"configurable": {"memory_enabled": True}}, "missing_identity")]:
        command = asyncio.run(workflow.write_research_brief({"messages": []}, config))
        assert command.update["memory_read_status"] == expected
        assert command.update["memory_retrieved_ids"] == []
    assert not path.exists()


def test_failed_or_rejected_reports_are_not_saved(monkeypatch, tmp_path):
    """模型失败、空正文以及已有来源检查拒绝的报告都不能污染长期记忆。"""
    path = tmp_path / "memory.sqlite3"
    monkeypatch.setenv("MEMORY_DB_PATH", str(path))
    monkeypatch.setattr(workflow, "configurable_model", RunnableLambda(lambda _: AIMessage(content="")))
    # 失败从节点传播，不能保存错误文本；数据库也不应因报告失败才被创建。
    with pytest.raises(workflow.ResearchExecutionError, match="empty_report"):
        asyncio.run(workflow.final_report_generation({"notes": ["facts"], "research_brief": "asyncio"}, settings()))
    config = settings()
    config["configurable"]["source_allowed_domains"] = ["docs.python.org"]
    with pytest.raises(workflow.ReportValidationError):
        asyncio.run(workflow.final_report_generation({"notes": [], "source_urls": []}, config))
    assert not path.exists()


def test_optional_storage_failure_keeps_report_and_exposes_status(monkeypatch, tmp_path):
    """记忆不可用不破坏已成功的研究，返回unavailable而不是伪造保存ID。"""
    monkeypatch.setenv("MEMORY_DB_PATH", str(tmp_path))
    monkeypatch.setattr(workflow, "configurable_model", RunnableLambda(lambda _: AIMessage(content=REPORT)))
    result = asyncio.run(workflow.final_report_generation(
        {"notes": ["evidence"], "research_brief": "asyncio cancellation", "source_urls": URLS}, settings()))
    assert result["final_report"] == REPORT
    assert result["memory_write_status"] == "unavailable" and result["memory_saved_id"] is None
    stub_brief(monkeypatch)
    command = asyncio.run(workflow.write_research_brief({"messages": []}, settings()))
    assert command.update["memory_read_status"] == "unavailable"


def test_compiled_main_graph_memory_switch_comparison(tmp_path):
    """防止节点单测通过但主图Schema/状态传递漏掉记忆；直接复用可运行演示。"""
    from scripts.run_memory_demo import experiment

    result = asyncio.run(experiment(tmp_path))
    assert result["passed"], result["checks"]
