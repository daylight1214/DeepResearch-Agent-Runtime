"""真实联网研究基线：记录节点、工具结果、来源及报告，不把降级报告当成通过。"""

import argparse
import asyncio
import json
import os
import re
from pathlib import Path
from time import perf_counter

from dotenv import load_dotenv


async def run(output: Path, timeout_seconds: float, *, topic: str | None = None, limits_override: dict | None = None):
    """调用真实主图；只有研究、成功搜索、来源和报告都存在才通过。"""
    load_dotenv(".env", override=True)
    # 仅改变本次验收进程，不修改用户 .env；这些限制用于控制研究规模。
    limits = {
        "ALLOW_CLARIFICATION": "false", "MAX_CONCURRENT_RESEARCH_UNITS": "1",
        "MAX_RESEARCHER_ITERATIONS": "2", "MAX_REACT_TOOL_CALLS": "3",
        "MAX_CONTENT_LENGTH": "6000", "TOOL_TIMEOUT_SECONDS": "90",
        "SEARCH_MAX_QUERIES_PER_CALL": "1", "SEARCH_MAX_RESULTS_PER_QUERY": "2",
        "SUMMARIZATION_MODEL_MAX_TOKENS": "2048", "RESEARCH_MODEL_MAX_TOKENS": "4096",
        "COMPRESSION_MODEL_MAX_TOKENS": "2048", "FINAL_REPORT_MODEL_MAX_TOKENS": "2048",
    }
    limits.update(limits_override or {})
    os.environ.update(limits)
    from langchain_core.messages import HumanMessage
    from langchain_core.callbacks import AsyncCallbackHandler
    from open_deep_research.deep_researcher import deep_researcher
    from open_deep_research.configuration import Configuration
    from open_deep_research.source_policy import canonical_source_url, report_source_check
    settings = Configuration.from_runnable_config()

    class ModelEvidence(AsyncCallbackHandler):
        """只记录调用结束原因与长度，不记录提示词、正文或内部思考原文。"""
        def __init__(self):
            self.calls = []
            self.tool_names = {}
            self.model_nodes = {}

        async def on_chat_model_start(self, serialized, messages, *, run_id, metadata=None, **kwargs):
            # 只记录节点名，既能定位压缩截断，也不会保存完整模型输入。
            self.model_nodes[run_id] = (metadata or {}).get("langgraph_node")

        async def on_tool_start(self, serialized, input_str, *, run_id, **kwargs):
            # 只保留工具名；工具输入可能含用户信息，不能写进日志。
            self.tool_names[run_id] = serialized.get("name", "")

        async def on_tool_end(self, result, *, run_id, **kwargs):
            # 独立于图的更新序列捕获实际工具结果，避免漏读 Command/子图输出。
            name = getattr(result, "name", None) or self.tool_names.get(run_id, "")
            content = str(getattr(result, "content", result))
            urls = re.findall(r"URL: (https?://\S+)", content)
            artifact = getattr(result, "artifact", None)
            if isinstance(artifact, dict) and "sources" in artifact:
                urls = [s["url"] for s in artifact["sources"] if isinstance(s, dict) and "url" in s]
            status = getattr(result, "status", "success")
            if name == "tavily_search" and status == "success":
                sources.update(canonical_source_url(url) for url in urls if canonical_source_url(url))
            tools.append({"name": name, "status": status, "source_count": len(urls)})

        async def on_tool_error(self, error, *, run_id, **kwargs):
            tools.append({"name": self.tool_names.get(run_id, ""), "status": "error", "source_count": 0})

        async def on_llm_end(self, response, **kwargs):
            for generations in response.generations:
                for generation in generations:
                    message = getattr(generation, "message", None)
                    if message is not None:
                        self.calls.append({
                            "node": self.model_nodes.get(kwargs.get("run_id")),
                            "finish_reason": message.response_metadata.get("finish_reason"),
                            "content_length": len(str(message.content)),
                            "tool_calls": [c["name"] for c in getattr(message, "tool_calls", [])],
                            "usage": message.usage_metadata,
                        })
                        print("MODEL_END:", message.response_metadata.get("finish_reason"),
                              "content_length=", len(str(message.content)), flush=True)

    model_evidence = ModelEvidence()

    started = perf_counter()
    nodes, tools, sources = set(), [], set()
    compression_steps = []
    report, error = "", None
    output.mkdir(parents=True, exist_ok=True)
    topic = topic or (
        "请用中文写一份不超过800字的MCP入门简报，解释tools/list发现工具与tools/call调用工具的流程。"
        "仅研究这一个主题，分派一个Researcher，必须实际搜索官方文档并给出至少两个可点击来源。"
        "为控制预算，每次搜索只用一个查询，不做无关拓展。"
    )
    async def consume_updates():
        """消费真实图更新；wait_for 同时兼容项目声明的 Python 3.10。"""
        nonlocal report
        async for _, update in deep_researcher.astream(
                {"messages": [HumanMessage(content=topic)]},
                {"recursion_limit": 35, "callbacks": [model_evidence]}, stream_mode="updates", subgraphs=True,
        ):
            for node, values in update.items():
                nodes.add(node)
                print("NODE:", node, flush=True)
                if not isinstance(values, dict):
                    values = getattr(values, "update", None)
                if not isinstance(values, dict):
                    continue
                if node == "compress_research":
                    calls = [c for c in model_evidence.calls if c.get("node") == "compress_research"]
                    # 节点返回说明该次压缩已被接纳；原始 length 尝试单独保留。
                    compression_steps.append({
                        "attempts": values.get("compression_attempts", 1),
                        "output_tokens_budget": values.get("compression_output_budget", settings.compression_model_max_tokens),
                        "accepted_finish_reason": calls[-1]["finish_reason"] if calls else None,
                    })
                for message in values.get("researcher_messages", []):
                    # 未知工具未进入 BaseTool，因此不会触发工具回调，需从节点补记失败。
                    status = message.get("status") if isinstance(message, dict) else getattr(message, "status", None)
                    if status == "error":
                        name = message.get("name") if isinstance(message, dict) else message.name
                        tools.append({"name": name, "status": "error", "source_count": 0})
                report = values.get("final_report", report)

    try:
        await asyncio.wait_for(consume_updates(), timeout_seconds)
    except Exception as exc:
        # 只保存异常类型，不能把可能携带 API Key 的服务端原文写入验收报告。
        error = type(exc).__name__
    citations = set(re.findall(r"https?://[^\s<>\]\)]+", report))
    cited_sources = sources & {canonical_source_url(url) for url in citations}
    cjk_chars = len(re.findall(r"[\u4e00-\u9fff]", report))
    required = {"write_research_brief", "researcher", "researcher_tools", "compress_research", "final_report_generation"}
    checks = {
        "required_nodes": required <= nodes,
        "successful_search_with_sources": bool(sources),
        "report_has_cited_search_sources": len(cited_sources) >= 2,
        "nonempty_report": len(report.strip()) >= 100,
        "report_cjk_chars_le_800": cjk_chars <= 800,
        "final_report_not_truncated": bool(model_evidence.calls) and model_evidence.calls[-1]["finish_reason"] == "stop",
        "report_not_failure_message": not report.startswith("Error generating final report"),
        "no_execution_error": error is None,
        "no_tool_errors": all(t["status"] == "success" for t in tools),
    }
    checked_sources = report_source_check(report, sorted(sources), settings.source_allowed_domains,
                                          settings.source_min_citations)
    if settings.source_allowed_domains:
        checks["source_policy_satisfied"] = checked_sources.passed
        checks["accepted_compression_complete"] = bool(compression_steps) and all(
            step["accepted_finish_reason"] == "stop" for step in compression_steps
        )
    if settings.report_max_cjk_chars is not None:
        checks["requested_cjk_limit_satisfied"] = cjk_chars <= settings.report_max_cjk_chars
    evidence = {"passed": all(checks.values()), "checks": checks, "error_type": error,
                "elapsed_seconds": round(perf_counter() - started, 2), "limits": limits, "report_cjk_chars": cjk_chars,
                "models": {name: getattr(settings, name) for name in ["research_model", "summarization_model", "compression_model", "final_report_model"]},
                "deepseek_thinking_enabled": settings.deepseek_thinking_enabled,
                "nodes": sorted(nodes), "tools": tools, "search_sources": sorted(sources),
                "cited_search_sources": sorted(cited_sources), "model_calls": model_evidence.calls,
                "compression_steps": compression_steps,
                "source_policy": {"allowed_domains": settings.source_allowed_domains,
                                  "passed": checked_sources.passed, "error_codes": checked_sources.error_codes,
                                  "valid_cited_urls": checked_sources.valid_cited_urls}}
    (output / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "report.md").write_text(report, encoding="utf-8")
    # 全量模型调用元数据写入文件；终端只显示结论，避免打印数百行。
    print(json.dumps({k: v for k, v in evidence.items() if k != "model_calls"}, ensure_ascii=False, indent=2), flush=True)
    return evidence["passed"]


def main():
    """必须显式指定 --live，防止读者误把付费联网验收当成离线演示。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="允许实际调用模型和搜索 API")
    parser.add_argument("--output", default="logs/research-baseline")
    parser.add_argument("--timeout", type=float, default=240)
    args = parser.parse_args()
    if not args.live:
        parser.error("真实联网验收需要 --live；会产生模型和搜索用量")
    if not asyncio.run(run(Path(args.output), args.timeout)):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
