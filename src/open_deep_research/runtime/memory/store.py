"""SQLite持久化：所有读写按用户限定，每次操作显式关闭连接。

使用标准库，不替换LangGraph checkpoint或MCP令牌Store；它们继续管理原职责。
没有常驻连接池和后台任务，适合当前单机学习项目。
"""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .models import MemoryStorageError, ResearchMemory


class SQLiteMemoryStore:
    """保存、列出和删除研究记忆；调用方负责检索相关性和身份认证。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    @contextmanager
    def _connection(self):
        """事务异常回滚，正常提交；closing确保Windows上也不会遗留文件锁。"""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=5)) as connection:
                with connection:
                    connection.execute("""CREATE TABLE IF NOT EXISTS research_memories (
                        user_id TEXT NOT NULL, id TEXT NOT NULL, topic TEXT NOT NULL,
                        summary TEXT NOT NULL, sources_json TEXT NOT NULL, created_at TEXT NOT NULL,
                        PRIMARY KEY (user_id, id))""")
                    yield connection
        except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
            raise MemoryStorageError("Research memory storage unavailable") from None

    def save(self, memory: ResearchMemory) -> None:
        """同一内容ID重复写入不增加行；所有值使用参数绑定，不拼接SQL。"""
        with self._connection() as connection:
            connection.execute("""INSERT INTO research_memories VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, id) DO NOTHING""", (
                memory.user_id, memory.id, memory.topic, memory.summary,
                json.dumps(memory.source_urls, ensure_ascii=False), memory.created_at,
            ))

    def list_recent(self, user_id: str, limit: int = 100) -> list[ResearchMemory]:
        """先在SQL中限定用户，再返回最近记录，禁止读全库后才在Python过滤。"""
        with self._connection() as connection:
            rows = connection.execute("""SELECT id, user_id, topic, summary, sources_json, created_at
                FROM research_memories WHERE user_id = ? ORDER BY created_at DESC, id LIMIT ?""",
                (user_id, limit)).fetchall()
            return [ResearchMemory(row[0], row[1], row[2], row[3], tuple(json.loads(row[4])), row[5]) for row in rows]

    def delete(self, user_id: str, memory_id: str) -> bool:
        """删除也检查所属用户，返回是否确实删除，便于本地清理学习记录。"""
        with self._connection() as connection:
            return connection.execute("DELETE FROM research_memories WHERE user_id = ? AND id = ?",
                                      (user_id, memory_id)).rowcount == 1
