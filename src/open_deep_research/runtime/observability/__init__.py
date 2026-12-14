"""本地可观测性核心入口：安全回调、JSONL汇总与可选图配置。"""

from .metrics import summarize_trace
from .tracer import ResearchTracer, configure_tracing

__all__ = ["ResearchTracer", "configure_tracing", "summarize_trace"]
