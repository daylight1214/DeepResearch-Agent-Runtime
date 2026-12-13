"""验收器本身也要回归：不能把报告存在或已走完节点误判为真实研究成功。"""

import asyncio
import json
import os
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.types import Command

from scripts import run_baseline


@pytest.mark.parametrize("case", ["success", "tool_error", "uncited", "truncated"])
def test_baseline_acceptance_requires_independent_evidence(monkeypatch, tmp_path, case):
    """固定图事件只测试采集判据，不用它替代真实联网验收结果。"""
    from open_deep_research import deep_researcher
    monkeypatch.setattr(run_baseline, "load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setattr(os, "environ", dict(os.environ))

    class Graph:
        async def astream(self, inputs, config, **kwargs):
            callback = config["callbacks"][0]
            await callback.on_tool_start({"name": "tavily_search"}, "fixture", run_id="fixture")
            await callback.on_tool_end(ToolMessage(
                content="URL: https://example.org/one\nURL: https://example.org/two",
                name="tavily_search", tool_call_id="fixture",
            ), run_id="fixture")
            for node in ["write_research_brief", "researcher", "compress_research"]:
                yield (), {node: {}}
            error = ToolMessage(content="classified", name="unknown", tool_call_id="bad", status="error")
            # Command 载荷和不进入 BaseTool 的未知工具都必须能被观察到。
            yield (), {"researcher_tools": Command(update={"researcher_messages": [error] if case == "tool_error" else []})}
            message = AIMessage(content="fixture", response_metadata={"finish_reason": "length" if case == "truncated" else "stop"})
            await callback.on_llm_end(SimpleNamespace(generations=[[SimpleNamespace(message=message)]]))
            report = "研究正文。" * 30
            if case != "uncited":
                report += " [one](https://example.org/one) [two](https://example.org/two)"
            yield (), {"final_report_generation": {"final_report": report}}

    monkeypatch.setattr(deep_researcher, "deep_researcher", Graph())
    passed = asyncio.run(run_baseline.run(tmp_path, 1))
    evidence = json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8"))
    assert passed == evidence["passed"] == (case == "success")
