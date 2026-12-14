"""复用LangChain回调的本地安全追踪：记录执行结构，不记录研究正文。

每次根调用写入独立JSONL，子节点/模型/工具通过parent_span_id关联。
日志失败只累计丢失事件，不改变业务结果；不替换已有LangSmith或实验回调。
"""

import asyncio
import hashlib
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4

from langchain_core.callbacks import AsyncCallbackHandler


NODES = {"clarify_with_user", "write_research_brief", "research_supervisor", "supervisor",
         "supervisor_tools", "researcher", "researcher_tools", "compress_research", "final_report_generation"}
TOOLS = {"think_tool", "tavily_search", "ResearchComplete"}
ERRORS = {"unknown_tool", "invalid_arguments", "execution_error", "timeout", "cancelled"}


def _uuid(value):
    """仅接收框架UUID，避免把调用方自定义字符串当运行ID写入日志。"""
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        return None


def _error_code(error):
    """只映射已知类型，不保存可能包含凭据的异常消息或动态异常类名。"""
    if isinstance(error, asyncio.CancelledError):
        return "cancelled"
    if isinstance(error, TimeoutError):
        return "timeout"
    return "execution_error"


def _tool_fields(name):
    """内置名称可读；动态工具仅保留指纹，防止名称本身夹带用户资料。"""
    name = name if isinstance(name, str) else ""
    return {"tool": name if name in TOOLS else "external_tool",
            "tool_fingerprint": hashlib.sha256(name.encode()).hexdigest()[:12]}


class ResearchTracer(AsyncCallbackHandler):
    """一份handler可用于并发研究；每个根UUID独立，活跃span仅在内存关联。"""

    run_inline = True

    def __init__(self, directory: str | Path = ".research_traces"):
        self.directory = Path(directory)
        self._active = {}
        self._lock = threading.RLock()
        self.dropped_events = 0

    def _write(self, event):
        """固定字段由内部构建；单次追加受锁保护，不输出底层I/O异常。"""
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            with (self.directory / (event["run_id"] + ".jsonl")).open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"timestamp": datetime.now(timezone.utc).isoformat(), **event}) + "\n")
        except (OSError, ValueError):
            self.dropped_events += 1

    def _start(self, span_id, parent_id, kind, metadata=None, name=None, extra=None):
        with self._lock:
            span_id, parent_id = _uuid(span_id), _uuid(parent_id)
            if span_id is None:
                return
            parent = self._active.get(parent_id)
            node = (metadata or {}).get("langgraph_node")
            node = node if node in NODES else (parent["node"] if parent else "other")
            root = kind == "chain" and parent is None
            # 内部Runnable链只用于关联；仅记录真正节点，避免同一节点出现大量重复日志。
            record = root or kind != "chain" or name == node
            actual_kind = "run" if root else "node" if kind == "chain" else kind
            event = {"run_id": parent["event"]["run_id"] if parent else span_id,
                     "span_id": span_id, "parent_span_id": parent_id, "kind": actual_kind,
                     "node": node, **(extra or {})}
            self._active[span_id] = {"event": event, "started": perf_counter(), "record": record, "node": node}
            if record:
                self._write({**event, "event": "start"})

    def _end(self, span_id, status="ok", error_code=None, extra=None):
        with self._lock:
            current = self._active.pop(_uuid(span_id), None)
            if current is None:
                return
            event = current["event"]
            if current["record"]:
                self._write({**event, "event": "end", "status": status,
                             "elapsed_ms": round((perf_counter() - current["started"]) * 1000, 3),
                             "error_code": error_code, **(extra or {})})
            if event["kind"] == "run":
                # 根结束后释放仍未闭合的内部关联，避免取消或异常让handler持续积累状态。
                self._active = {key: value for key, value in self._active.items()
                                if value["event"]["run_id"] != event["run_id"]}

    async def on_chain_start(self, serialized, inputs, *, run_id, parent_run_id=None, metadata=None, **kwargs):
        self._start(run_id, parent_run_id, "chain", metadata, kwargs.get("name"))

    async def on_chain_end(self, outputs, *, run_id, **kwargs):
        self._end(run_id)

    async def on_chain_error(self, error, *, run_id, **kwargs):
        code = _error_code(error)
        self._end(run_id, "cancelled" if code == "cancelled" else "error", code)

    async def on_chat_model_start(self, serialized, messages, *, run_id, parent_run_id=None, metadata=None, **kwargs):
        self._start(run_id, parent_run_id, "model", metadata)

    async def on_llm_start(self, serialized, prompts, *, run_id, parent_run_id=None, metadata=None, **kwargs):
        self._start(run_id, parent_run_id, "model", metadata)

    async def on_llm_end(self, response, *, run_id, **kwargs):
        # 当前项目单次模型调用返回一个候选；批量/多候选用量不明确时记missing，不猜测。
        generations = [generation for batch in response.generations for generation in batch]
        usage = getattr(getattr(generations[0], "message", None), "usage_metadata", None) if len(generations) == 1 else None
        safe = {}
        for key in ("input_tokens", "output_tokens", "total_tokens"):
            value = usage.get(key) if isinstance(usage, dict) else None
            safe[key] = value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 10**9 else None
        self._end(run_id, extra={**safe, "usage_missing": any(value is None for value in safe.values())})

    async def on_llm_error(self, error, *, run_id, **kwargs):
        code = _error_code(error)
        self._end(run_id, "cancelled" if code == "cancelled" else "error", code,
                  {"usage_missing": True, "input_tokens": None, "output_tokens": None, "total_tokens": None})

    async def on_tool_start(self, serialized, input_str, *, run_id, parent_run_id=None, metadata=None, **kwargs):
        self._start(run_id, parent_run_id, "tool", metadata, extra=_tool_fields((serialized or {}).get("name")))

    async def on_tool_end(self, output, *, run_id, **kwargs):
        failed = getattr(output, "status", None) == "error"
        self._end(run_id, "error" if failed else "ok", "execution_error" if failed else None)

    async def on_tool_error(self, error, *, run_id, **kwargs):
        code = _error_code(error)
        self._end(run_id, "cancelled" if code == "cancelled" else "error", code)

    def record_tool_result(self, parent_id, name, status, elapsed_ms, error_code=None):
        """补记Runtime已处理的错误（如未知工具），不依赖SDK是否抛出了异常。"""
        with self._lock:
            parent_id = _uuid(parent_id)
            parent = self._active.get(parent_id)
            if parent is None:
                return
            self._write({"run_id": parent["event"]["run_id"], "span_id": str(uuid4()),
                         "parent_span_id": parent_id, "kind": "tool_runtime", "node": parent["node"],
                         "event": "tool_result", "status": status, "elapsed_ms": round(elapsed_ms, 3),
                         "error_code": error_code if error_code in ERRORS else None, **_tool_fields(name)})


def runtime_tracers(config):
    """从已经转发的RunnableConfig取得本地handler和父span，不修改其他回调。"""
    callbacks = config.get("callbacks") if config else None
    handlers = callbacks if isinstance(callbacks, list) else getattr(callbacks, "handlers", [])
    return [(handler, getattr(callbacks, "parent_run_id", None)) for index, handler in enumerate(handlers)
            if isinstance(handler, ResearchTracer) and handler not in handlers[:index]]


def configure_tracing(graph):
    """仅进程环境控制自动记录和目录；关闭时返回原图，不创建日志文件。"""
    if os.getenv("RESEARCH_TRACE_ENABLED", "false").lower() != "true":
        return graph
    return graph.with_config(callbacks=[ResearchTracer(os.getenv("RESEARCH_TRACE_DIR", ".research_traces"))])
