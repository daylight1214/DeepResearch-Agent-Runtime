"""验收关键失败传播、并发清理及主图追踪；模型为替身，无外部API调用。"""

import asyncio
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda

from open_deep_research import deep_researcher as workflow
from open_deep_research.runtime.memory import MemoryManager
from open_deep_research.runtime.observability import ResearchTracer, summarize_trace
from open_deep_research.state import ResearchQuestion


CANARY = "SYNTHETIC_PRIVATE_FAILURE_6472"


def supervisor_state():
    """构造两个实际研究分派，一个触发失败/取消，一个等待被清理。"""
    return {"supervisor_messages": [AIMessage(content="", tool_calls=[
        {"name": "ConductResearch", "id": name, "args": {"research_topic": name}}
        for name in ("failure", "waiting")
    ])], "research_iterations": 1}


@pytest.mark.parametrize("mode", ["failure", "cancel"])
def test_research_failure_or_cancellation_waits_for_sibling_cleanup(monkeypatch, mode):
    """失败不能转END；父任务返回前必须完成兄弟任务finally，取消保留原语义。"""
    async def run():
        started, cleaned = asyncio.Event(), asyncio.Event()

        async def research(state):
            if state["research_topic"] == "failure":
                await started.wait()
                if mode == "failure":
                    raise RuntimeError(CANARY)
                await asyncio.Event().wait()
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleaned.set()

        monkeypatch.setattr(workflow, "researcher_subgraph", RunnableLambda(research))
        task = asyncio.create_task(workflow.supervisor_tools(supervisor_state(), {
            "configurable": {"max_concurrent_research_units": 2},
        }))
        if mode == "cancel":
            await asyncio.wait_for(started.wait(), 2)
            task.cancel()
        expected = workflow.ResearchExecutionError if mode == "failure" else asyncio.CancelledError
        with pytest.raises(expected) as caught:
            await asyncio.wait_for(task, 2)
        assert cleaned.is_set(), "研究失败后仍遗留兄弟任务"
        if mode == "failure":
            assert caught.value.stage == "research" and caught.value.error_code == "execution_error"
            assert CANARY not in str(caught.value)

    asyncio.run(run())


class ContextLimitError(RuntimeError):
    """只模拟提供方上下文错误字段，避免真实模型调用和凭据。"""

    code = "context_length_exceeded"
    type = "invalid_request_error"


def test_invalid_later_research_call_starts_no_earlier_task(monkeypatch):
    """模型第二项参数缺失时，不能已经启动第一项研究并留下后台任务。"""
    invoked = AsyncMock()
    monkeypatch.setattr(workflow, "researcher_subgraph", RunnableLambda(invoked))
    state = supervisor_state()
    state["supervisor_messages"][0].tool_calls[1]["args"] = {}
    with pytest.raises(workflow.ResearchExecutionError, match="execution_error"):
        asyncio.run(workflow.supervisor_tools(state, {}))
    invoked.assert_not_awaited()


@pytest.mark.parametrize("mode,code", [
    ("failure", "execution_error"), ("empty", "empty_report"), ("whitespace", "empty_report"),
    ("context", "context_limit"),
])
def test_writer_failure_is_safe_and_never_trims_or_saves_evidence(monkeypatch, mode, code):
    """失败只调用一次，不靠裁掉证据重试，也不将错误或空正文写入长期记忆。"""
    calls = []
    notes = ["EVIDENCE_BEGIN_" + "事实" * 1000 + "_EVIDENCE_END"]
    saved = AsyncMock()
    monkeypatch.setattr(MemoryManager, "remember", saved)

    def writer(messages):
        calls.append(messages[0].content)
        if mode in {"empty", "whitespace"}:
            return AIMessage(content="" if mode == "empty" else " \n ")
        raise ContextLimitError(CANARY) if mode == "context" else RuntimeError(CANARY)

    monkeypatch.setattr(workflow, "configurable_model", RunnableLambda(writer))
    with pytest.raises(workflow.ResearchExecutionError) as caught:
        asyncio.run(workflow.final_report_generation({"notes": notes}, {
            "configurable": {"final_report_model": "deepseek:deepseek-flash"},
        }))
    assert (caught.value.stage, caught.value.error_code) == ("report", code)
    assert CANARY not in str(caught.value)
    assert len(calls) == 1 and notes[0] in calls[0]
    saved.assert_not_awaited()


@pytest.mark.parametrize("stage", ["research", "report"])
def test_main_graph_failure_stops_report_or_memory_and_marks_trace_error(monkeypatch, tmp_path, stage):
    """真实主图失败必须到达调用方与根追踪；研究失败时写作节点不能继续运行。"""
    tracer = ResearchTracer(tmp_path / "traces")
    report_calls = []
    saved = AsyncMock()
    monkeypatch.setattr(MemoryManager, "remember", saved)
    monkeypatch.setenv("MEMORY_DB_PATH", str(tmp_path / "memory.sqlite3"))
    monkeypatch.setattr(workflow, "with_validated_structured_output", lambda *args, **kwargs:
                        RunnableLambda(lambda _: ResearchQuestion(research_brief="故障验收主题")))

    class FixedModel:
        """监督器固定分派或结束，报告模型固定报错，其余主图节点真实执行。"""

        def bind_tools(self, tools):
            """替换Supervisor输出，保留其with_retry和with_config调用链。"""
            call = ({"name": "ConductResearch", "args": {"research_topic": "故障验收主题"}, "id": "r"}
                    if stage == "research" else {"name": "ResearchComplete", "args": {}, "id": "done"})
            return RunnableLambda(lambda _: AIMessage(content="", tool_calls=[call]))

        def with_config(self, config):
            """写作入口仍由真实节点选择模型并配置。"""
            return self

        async def ainvoke(self, messages):
            """记录写作是否发生，用于证明研究失败会阻断下游。"""
            report_calls.append(messages)
            raise RuntimeError(CANARY)

    async def fail_research(state):
        """子研究失败发生在真实Supervisor分派后。"""
        raise RuntimeError(CANARY)

    monkeypatch.setattr(workflow, "configurable_model", FixedModel())
    monkeypatch.setattr(workflow, "researcher_subgraph", RunnableLambda(fail_research))
    with pytest.raises(workflow.ResearchExecutionError) as caught:
        asyncio.run(workflow.deep_researcher.ainvoke({"messages": [HumanMessage(content="测试研究")]}, {
            "callbacks": [tracer], "recursion_limit": 20,
            "configurable": {"allow_clarification": False, "memory_enabled": True,
                             "langgraph_auth_user_id": "failure-review-user"},
        }))
    assert caught.value.stage == stage
    assert len(report_calls) == (0 if stage == "research" else 1)
    saved.assert_not_awaited()
    paths = list((tmp_path / "traces").glob("*.jsonl"))
    assert len(paths) == 1
    assert summarize_trace(paths[0])["status"] == "error"
    assert CANARY not in paths[0].read_text(encoding="utf-8")
    assert not tracer._active, "失败后追踪不应残留活动span"
