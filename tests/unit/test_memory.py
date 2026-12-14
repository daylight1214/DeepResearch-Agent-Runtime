"""记忆核心验收：持久化、检索隔离、去重写入及存储失败，不调用外部服务。"""

import asyncio
import json
import os
import subprocess
import sys

import pytest

from open_deep_research.runtime.memory import MemoryManager, MemoryStorageError, workflow_memory


def test_persistence_after_real_process_restart_and_user_isolation(tmp_path):
    """写入进程结束后，新Python进程仍可读；另一用户没有相同记录。"""
    path = tmp_path / "memory.sqlite3"
    manager = MemoryManager(path)
    identifier = asyncio.run(manager.remember("alice", "asyncio cancellation", "shield protects inner task", ["https://example.org/source"]))
    script = """
import asyncio,json,sys
from open_deep_research.runtime.memory import MemoryManager
async def main():
    manager=MemoryManager(sys.argv[1])
    own=await manager.recall('alice','asyncio shield cancellation')
    other=await manager.recall('bob','asyncio shield cancellation')
    print(json.dumps({'ids':[m.id for m in own],'other':len(other)}))
asyncio.run(main())
"""
    result = subprocess.run([sys.executable, "-c", script, str(path)], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0
    assert json.loads(result.stdout) == {"ids": [identifier], "other": 0}


def test_unrelated_topics_are_not_recalled_and_write_is_idempotent(tmp_path):
    """相同结果重放不增加记录；无关SQLite任务不会拿到asyncio记忆。"""
    async def scenario():
        manager = MemoryManager(tmp_path / "memory.sqlite3")
        args = ("alice", "asyncio cancellation", "memory evidence", ["https://example.org/a"])
        first = await manager.remember(*args)
        assert await manager.remember(*args) == first
        assert len(manager.store.list_recent("alice")) == 1
        assert await manager.recall("alice", "SQLite transaction rollback") == []
        assert await manager.recall("alice", "研究报告") == []
        return manager, first
    manager, identifier = asyncio.run(scenario())
    assert not manager.store.delete("bob", identifier)
    assert manager.store.delete("alice", identifier)
    assert manager.store.list_recent("alice") == []
    # 显式关闭连接，文件在Windows上也应可立即重命名和移除。
    renamed = tmp_path / "closed.sqlite3"
    manager.store.path.rename(renamed)
    renamed.unlink()


def test_summary_limit_and_chinese_topic_matching(tmp_path):
    """记忆是有限节选，不通过额外LLM摘要；中文主题也具备基础词面召回。"""
    async def scenario():
        manager = MemoryManager(tmp_path / "memory.sqlite3")
        await manager.remember("alice", "异步任务取消", "正文" * 2000, ["https://example.org/a", "https://example.org/a#x"])
        result = await manager.recall("alice", "异步任务取消清理")
        assert len(result) == 1 and len(result[0].summary) == 2000
        assert result[0].source_urls == ("https://example.org/a",)
        assert result[0].created_at.endswith("+00:00")
    asyncio.run(scenario())


def test_storage_failure_is_safe_and_has_no_original_path(tmp_path):
    """路径是目录时明确报告可恢复错误，不泄露底层路径或数据库异常。"""
    manager = MemoryManager(tmp_path)
    with pytest.raises(MemoryStorageError) as caught:
        asyncio.run(manager.remember("alice", "topic", "report", []))
    assert str(tmp_path) not in str(caught.value)


def test_identity_uses_server_field_or_explicit_local_environment(monkeypatch, tmp_path):
    """客户端owner/user_id和数据库路径不能决定读哪个用户或写哪个文件。"""
    monkeypatch.delenv("MEMORY_LOCAL_USER_ID", raising=False)
    monkeypatch.setenv("MEMORY_DB_PATH", str(tmp_path / "trusted.sqlite3"))
    forged = {"metadata": {"owner": "alice"}, "configurable": {"user_id": "alice", "memory_db_path": "untrusted.sqlite3"}}
    assert workflow_memory(forged, True) == (None, None)
    manager, owner = workflow_memory({"configurable": {"langgraph_auth_user_id": "bob"}}, True)
    assert owner == "bob" and manager.store.path == tmp_path / "trusted.sqlite3"
    monkeypatch.setenv("MEMORY_LOCAL_USER_ID", "local-learner")
    assert workflow_memory({}, True)[1] == "local-learner"
    assert workflow_memory({"configurable": {"langgraph_auth_user_id": "bob"}}, True)[1] == "bob"
    assert workflow_memory({}, False) == (None, None)
    assert not (tmp_path / "trusted.sqlite3").exists()


@pytest.mark.parametrize("topic,report", [("", "report"), ("topic", "")])
def test_empty_memory_is_rejected_before_storage(tmp_path, topic, report):
    """没有有效主题或报告就不创建数据库，避免无意义记录积累。"""
    path = tmp_path / "memory.sqlite3"
    with pytest.raises(ValueError):
        asyncio.run(MemoryManager(path).remember("alice", topic, report, []))
    assert not path.exists()
