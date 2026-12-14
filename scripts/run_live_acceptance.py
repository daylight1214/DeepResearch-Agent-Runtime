"""真实双任务收尾验收：DeepSeek + 官方文档HTTP MCP + 主图 + 记忆 + 追踪。

必须显式传--live，会产生模型用量。资料来自固定白名单官方页面，模型回复不替换；
这验证限定业务场景的功能闭环，不是通用准确率评测。仅改变本次进程环境，
不修改.env；输出必须为新目录，历史失败与报告不能被重跑覆盖。
"""

import argparse
import asyncio
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
from time import perf_counter

from langchain_core.callbacks import AsyncCallbackHandler


ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = [
    ("asyncio shield", "https://docs.python.org/3.11/library/asyncio-task.html", "shielding-from-cancellation"),
    ("asyncio exceptions", "https://docs.python.org/3.11/library/asyncio-exceptions.html", "exceptions"),
]


class SectionText(HTMLParser):
    """提取Sphinx指定section及其子节；缺失时拒绝，不以导航或空页冒充资料。"""

    def __init__(self, section_id):
        super().__init__()
        self.section_id, self.depth, self.parts = section_id, 0, []

    def handle_starttag(self, tag, attrs):
        """只在明确section范围内收集文本，嵌套section一起保留。"""
        if tag == "section":
            if self.depth:
                self.depth += 1
            elif dict(attrs).get("id") == self.section_id:
                self.depth = 1

    def handle_endtag(self, tag):
        """匹配section出口，防止无关页面内容进入节选。"""
        if tag == "section" and self.depth:
            self.depth -= 1

    def handle_data(self, data):
        """保留正文数据；工具会明确告知模型这是节选而非完整页面。"""
        if self.depth:
            self.parts.append(data)

    def text(self):
        """返回规范空白后的节选；没有实质内容时明确失败。"""
        value = " ".join(" ".join(self.parts).split())
        if len(value) < 80:
            raise ValueError("official_document_section_missing")
        return value[:6000]


class AcceptanceEvidence(AsyncCallbackHandler):
    """限制请求并记录安全元数据；提示词只用于内存布尔检查，不写入证据。"""

    raise_error = True
    run_inline = True

    def __init__(self, max_calls=20):
        self.max_calls, self.started, self.task = max_calls, 0, 0
        self.calls, self.errors, self.nodes = [], [], {}
        self.previous_report, self.memory_visible = "", False

    async def on_chat_model_start(self, serialized, messages, *, run_id, metadata=None, **kwargs):
        """在实际模型请求前限制全轮次数；只验证历史参考是否进入第二任务监督器。"""
        self.started += 1
        if self.started > self.max_calls:
            raise RuntimeError("acceptance_model_call_budget_exceeded")
        node = (metadata or {}).get("langgraph_node", "other")
        self.nodes[run_id] = node
        if self.task == 2 and node == "supervisor" and self.previous_report:
            # 记忆渲染为JSON，换行/引号经过转义，不能用未转义正文做错误的未命中判断。
            expected = json.dumps(self.previous_report, ensure_ascii=False)[1:-1]
            self.memory_visible |= any(expected in str(message.content) and "历史研究参考" in str(message.content)
                                       for batch in messages for message in batch)

    async def on_llm_end(self, response, *, run_id, **kwargs):
        """记录节点、结束原因和提供方usage，不保存正文、请求或思考原文。"""
        node = self.nodes.pop(run_id, "other")
        for generations in response.generations:
            for generation in generations:
                message = getattr(generation, "message", None)
                if message is not None:
                    usage = message.usage_metadata
                    self.calls.append({"task": self.task, "node": node,
                                       "finish_reason": message.response_metadata.get("finish_reason"),
                                       "usage": {key: usage.get(key) for key in ("input_tokens", "output_tokens", "total_tokens")}
                                                if usage else None})
        print(f"MODEL_END task={self.task} node={node}", flush=True)

    async def on_llm_error(self, error, *, run_id, **kwargs):
        """失败只记录类型，不输出可能带凭据的服务端错误原文。"""
        self.errors.append({"task": self.task, "node": self.nodes.pop(run_id, "other"), "type": type(error).__name__})


def configure_process(output):
    """读取密钥到当前进程，覆盖验收规模与隔离路径，不改写用户配置文件。"""
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=True)
    if not os.getenv("DEEPSEEK_API_KEY"):
        raise ValueError("DEEPSEEK_API_KEY is required for live acceptance")
    os.environ.update({
        "ALLOW_CLARIFICATION": "false", "GET_API_KEYS_FROM_CONFIG": "false",
        "MAX_CONCURRENT_RESEARCH_UNITS": "1", "MAX_RESEARCHER_ITERATIONS": "2", "MAX_REACT_TOOL_CALLS": "3",
        "MAX_STRUCTURED_OUTPUT_RETRIES": "1", "RESEARCH_MODEL_MAX_TOKENS": "3072",
        "COMPRESSION_MODEL_MAX_TOKENS": "2048", "COMPRESSION_MAX_OUTPUT_TOKENS": "8192",
        "COMPRESSION_MAX_ATTEMPTS": "3", "FINAL_REPORT_MODEL_MAX_TOKENS": "2048",
        "DEEPSEEK_THINKING_ENABLED": "false", "SEARCH_API": "none", "TOOL_TIMEOUT_SECONDS": "90",
        "SOURCE_ALLOWED_DOMAINS": '["docs.python.org"]', "SOURCE_MIN_CITATIONS": "2",
        "REPORT_MAX_CJK_CHARS": "500", "REPORT_MAX_REVISIONS": "1",
        "COMPRESSION_CONTEXT_FORMAT": "compact", "COMPRESSION_INPUT_TOKEN_BUDGET": "60000",
        "MEMORY_ENABLED": "true", "MEMORY_DB_PATH": str(output / "memory.sqlite3"),
        "MCP_DISCOVERY_STRICT": "true", "RESEARCH_TRACE_ENABLED": "false",
        "LANGSMITH_TRACING": "false", "LANGCHAIN_TRACING_V2": "false",
    })
    os.environ.pop("MEMORY_LOCAL_USER_ID", None)


async def run(output, timeout_seconds):
    """通过真实图连续执行独立任务；任何关键检查失败都保留证据并返回非零状态。"""
    import httpx
    from langchain_core.messages import HumanMessage
    from open_deep_research import deep_researcher as workflow
    from open_deep_research.configuration import Configuration
    from open_deep_research.runtime.memory import MemoryManager
    from open_deep_research.runtime.observability import ResearchTracer, summarize_trace
    from open_deep_research.source_policy import report_source_check
    if __package__:
        from .run_mcp_demo import local_mcp_server
    else:
        from run_mcp_demo import local_mcp_server

    observer = AcceptanceEvidence()
    fetched, rows, traces = [], [], []
    owner = "final-acceptance-user"
    prompts = [
        "研究主题：Python asyncio cancellation shield。请基于Python3.11官方资料，用中文解释调用者取消时"
        "shield保护谁、调用者会收到什么、CancelledError应如何处理。研究简述保留上述英文主题词。",
        "研究主题：Python asyncio cancellation shield。继续研究同一主题：比较调用者取消与被保护内部任务"
        "自身取消两种情况，并说明如何等待仍在运行的任务。研究简述保留上述英文主题词。",
    ]
    instruction = (
        "只分派一个Researcher。必须调用official__read_asyncio_docs实际读取本轮资料，读取一次即可；"
        "不要依靠历史记忆代替本轮工具调用。只研究指定范围，不做额外搜索，"
        "最终报告不超过500汉字，至少引用工具实际返回的两个不同官方页面，并完整结束。"
    )
    async with local_mcp_server() as (url, observed, server):
        async def read_asyncio_docs() -> str:
            """Fetch official Python 3.11 shield and exception documentation excerpts, with source URLs."""
            # 白名单不接受模型提供的任意URL；真实HTTP获取失败会作为工具失败，绝不返回固定假资料。
            sections = []
            async with httpx.AsyncClient(timeout=25, follow_redirects=False) as client:
                for index, (title, page, section_id) in enumerate(DOCUMENTS, 1):
                    response = await client.get(page)
                    response.raise_for_status()
                    parser = SectionText(section_id)
                    parser.feed(response.text)
                    excerpt = parser.text()
                    fetched.append({"task": observer.task, "url": page, "status": response.status_code,
                                    "section": section_id, "characters": len(excerpt),
                                    "excerpt_sha256": hashlib.sha256(excerpt.encode("utf-8")).hexdigest()})
                    sections.append(f"--- SOURCE {index}: {title} ---\nURL: {page}\n\n"
                                    f"官方页面节选（最多6000字符，不是完整页面）：\n{excerpt}")
            return "\n\n".join(sections)

        # 复用已验收的本地HTTP生命周期，只授权资料工具，模型不能调用其他演示工具。
        server.add_tool(read_asyncio_docs, name="read_asyncio_docs")
        os.environ["MCP_SERVERS"] = json.dumps([{"name": "official", "url": url, "tools": ["read_asyncio_docs"]}])
        settings = Configuration.from_runnable_config()
        for index, prompt in enumerate(prompts, 1):
            observer.task = index
            folder = output / f"task-{index}"
            folder.mkdir()
            tracer = ResearchTracer(folder / "traces")
            result, contexts, initial, failure = {}, [], None, None
            started = perf_counter()

            async def consume():
                """主图values取得完整结果；子图updates只保存压缩计数，不落盘原始消息。"""
                nonlocal result, initial
                async for namespace, mode, data in workflow.deep_researcher.astream(
                    {"messages": [HumanMessage(content=prompt + instruction)]},
                    {"recursion_limit": 30, "callbacks": [tracer, observer],
                     "configurable": {"langgraph_auth_user_id": owner, "thread_id": f"final-task-{index}"}},
                    stream_mode=["updates", "values"], subgraphs=True,
                ):
                    if mode == "values" and not namespace:
                        result = data
                        if initial is None and data.get("memory_write_status") == "not_attempted":
                            initial = {"source_urls_empty": data.get("source_urls") == [],
                                       "memory_ids": data.get("memory_retrieved_ids", [])}
                    elif mode == "updates" and isinstance(data, dict) and "compress_research" in data:
                        update = data["compress_research"]
                        contexts.append({"context": update.get("compression_context", {}),
                                         "attempts": update.get("compression_attempts"),
                                         "source_count": len(update.get("source_urls", []))})

            try:
                await asyncio.wait_for(consume(), timeout=timeout_seconds)
            except Exception as error:
                # 原始异常不落盘；高层阶段/错误码与模型错误类型共同定位失败。
                failure = {"type": type(error).__name__, "code": getattr(error, "error_code", None)}
            report = result.get("final_report", "") if failure is None else ""
            checked = report_source_check(report, result.get("source_urls", []), ["docs.python.org"], 2)
            current_pages = {row["url"] for row in fetched if row["task"] == index}
            trace_paths = list((folder / "traces").glob("*.jsonl"))
            trace = summarize_trace(trace_paths[0]) if len(trace_paths) == 1 else {}
            traces.append(trace)
            checks = {
                "completed_without_exception": failure is None,
                "nonempty_report": bool(report.strip()), "source_policy_passed": checked.passed,
                "report_cjk_chars_le_500": len(re.findall(r"[\u4e00-\u9fff]", report)) <= 500,
                "real_current_docs_retrieved": current_pages == {row[1] for row in DOCUMENTS},
                "ledger_matches_current_retrieval": set(result.get("source_urls", [])) == current_pages and bool(current_pages),
                "historical_sources_not_preloaded": bool(initial) and initial["source_urls_empty"],
                "memory_saved": result.get("memory_write_status") == "saved",
                "readonly_bounded_compression": bool(contexts) and all(
                    item["context"].get("compact_format") == 1 and item["source_count"] == 2
                    and item["context"].get("estimated_input_tokens", 60001) <= 60000 for item in contexts),
                "trace_complete_and_tools_successful": trace.get("status") == "ok" and trace.get("tool_runtime_calls", 0) > 0
                    and not trace.get("tool_runtime_errors") and not tracer.dropped_events and not tracer._active,
            }
            row = {"task": index, "passed": all(checks.values()), "checks": checks, "error": failure,
                   "elapsed_seconds": round(perf_counter() - started, 3), "research_brief": result.get("research_brief"),
                   "memory_ids": result.get("memory_retrieved_ids", []), "saved_id": result.get("memory_saved_id"),
                   "source_urls": result.get("source_urls", []), "cited_urls": checked.valid_cited_urls,
                   "report_cjk_chars": len(re.findall(r"[\u4e00-\u9fff]", report)), "compression": contexts}
            rows.append(row)
            (folder / "report.md").write_text(report, encoding="utf-8")
            (folder / "evidence.json").write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps({"task": index, "passed": row["passed"], "checks": checks, "error": failure}, ensure_ascii=False), flush=True)
            if not row["passed"]:
                break
            observer.previous_report = report.strip()[:2000]

        # 不改变生产发现阈值；等待已完成调用的短会话清理并核对真实DELETE。
        for _ in range(100):
            if observed.initializes == observed.deletes and not server.session_manager._server_instances:
                break
            await asyncio.sleep(0.01)
        sessions = {"initialize": observed.initializes, "delete": observed.deletes,
                    "active": len(server.session_manager._server_instances)}

    persisted = await MemoryManager(output / "memory.sqlite3").recall(owner, "asyncio cancellation shield")
    checks = {"both_live_tasks_passed": len(rows) == 2 and all(row["passed"] for row in rows),
              "second_task_recalled_first": len(rows) == 2 and rows[0]["saved_id"] in rows[1]["memory_ids"],
              "reference_seen_by_real_supervisor": observer.memory_visible,
              "memory_read_after_reopen": bool(persisted),
              "mcp_sessions_closed": sessions["initialize"] == sessions["delete"] and sessions["active"] == 0}
    record = {"passed": all(checks.values()), "checks": checks, "tasks": rows, "fetched_docs": fetched,
              "mcp_sessions": sessions, "model_calls_started": observer.started, "model_calls": observer.calls,
              "model_errors": observer.errors, "traces": traces,
              "models": {key: getattr(settings, key) for key in ("research_model", "compression_model", "final_report_model")},
              "scope": "live models and official document HTTP requests; actual local MCP/main graph/runtime/context/SQLite/tracer; no Tavily; not an accuracy benchmark"}
    (output / "result.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"passed": record["passed"], "checks": checks, "mcp_sessions": sessions,
                      "model_calls_started": observer.started}, ensure_ascii=False), flush=True)
    return record["passed"]


def main():
    """显式启用付费模型、新目录和有限超时；不自动重跑失败实验。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("logs/final-live-acceptance"))
    parser.add_argument("--timeout", type=float, default=240)
    args = parser.parse_args()
    if not args.live:
        parser.error("需要--live；会产生真实模型用量")
    if args.timeout <= 0:
        parser.error("timeout必须为正数")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    configure_process(output)
    if not asyncio.run(run(output, args.timeout)):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
