"""研究记忆的数据契约：持久化报告节选，不复制运行状态或认证令牌。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ResearchMemory:
    """某用户的一条历史研究记录；sources是历史出处，不是本次新证据。"""

    id: str
    user_id: str
    topic: str
    summary: str
    source_urls: tuple[str, ...]
    created_at: str


class MemoryStorageError(RuntimeError):
    """可恢复的存储故障；不携带数据库路径、SQL或资料原文。"""
