"""不收费的记忆前后实验：真实主图和SQLite，仅模型回复使用固定替身。

先完成任务A，再用全新的输入运行相关任务B；不携带A的消息历史。
对比memory_enabled关闭/开启的效果，不测LLM生成质量、Token或速度。
"""

import argparse
import asyncio
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda

from open_deep_research import deep_researcher as workflow
from open_deep_research.runtime.memory import MemoryManager
from open_deep_research.state import ResearchQuestion


async def experiment(directory: Path) -> dict:
    """每组使用独立数据库；只有开关不同，任务/固定回复/其余参数保持一致。"""
    rows = []
    for enabled in [False, True]:
        seen = []
        path = directory / ("enabled.sqlite3" if enabled else "disabled.sqlite3")
        class FixedModel:
            """Supervisor只结束研究；报告返回固定正文，避免网络与生成随机性。"""
            def bind_tools(self, tools):
                def plan(messages):
                    seen.append("\n".join(str(message.content) for message in messages))
                    return AIMessage(content="", tool_calls=[{"name": "ResearchComplete", "id": "finish", "args": {}}])
                return RunnableLambda(plan)
            def with_config(self, config):
                return self
            async def ainvoke(self, messages):
                return AIMessage(content="asyncio研究：shield保护内部任务，调用者仍可能收到取消异常。")
        def structured(*args, **kwargs):
            # 当前用户消息进入简述，而非让上次状态或固定测试主题掩盖检索行为。
            def brief(messages):
                text = messages[0].content
                topic = "SQLite transaction rollback" if "SQLite" in text else "asyncio shield cancellation"
                return ResearchQuestion(research_brief=topic)
            return RunnableLambda(brief)
        environment = {key: value for key, value in os.environ.items()
                       if key not in {"MEMORY_ENABLED", "MEMORY_LOCAL_USER_ID", "SOURCE_ALLOWED_DOMAINS", "ALLOW_CLARIFICATION"}}
        environment["MEMORY_DB_PATH"] = str(path)
        def config(owner, thread):
            return {"recursion_limit": 20, "configurable": {"memory_enabled": enabled,
                    "allow_clarification": False, "langgraph_auth_user_id": owner, "thread_id": thread}}
        with patch.dict(os.environ, environment, clear=True), \
             patch.object(workflow, "configurable_model", FixedModel()), \
             patch.object(workflow, "with_validated_structured_output", structured):
            first = await workflow.deep_researcher.ainvoke(
                {"messages": [HumanMessage(content="研究asyncio取消机制")]}, config("alice", "task-a"))
            second = await workflow.deep_researcher.ainvoke(
                {"messages": [HumanMessage(content="研究asyncio shield取消行为")]}, config("alice", "task-b"))
            second_seen = seen[-1]
            other = await workflow.deep_researcher.ainvoke(
                {"messages": [HumanMessage(content="研究asyncio取消机制")]}, config("bob", "task-c"))
            unrelated = await workflow.deep_researcher.ainvoke(
                {"messages": [HumanMessage(content="研究SQLite事务")]}, config("alice", "task-d"))
        persisted = await MemoryManager(path).recall("alice", "asyncio cancellation") if enabled else []
        rows.append({"enabled": enabled, "first_saved": bool(first.get("memory_saved_id")),
                     "related_recall_count": len(second.get("memory_retrieved_ids", [])),
                     "historical_reference_seen_by_supervisor": "历史研究参考" in second_seen,
                     "related_read_status": second.get("memory_read_status"),
                     "other_user_recall_count": len(other.get("memory_retrieved_ids", [])),
                     "unrelated_recall_count": len(unrelated.get("memory_retrieved_ids", [])),
                     "persisted_after_reopen": bool(persisted),
                     "current_source_urls_unchanged": second.get("source_urls", []) == [],
                     "disabled_database_absent": enabled or not path.exists()})
    old, new = rows
    checks = {"baseline_no_cross_task_reference": old["related_recall_count"] == 0 and not old["historical_reference_seen_by_supervisor"],
              "new_reference_reaches_actual_supervisor": new["related_recall_count"] == 1 and new["historical_reference_seen_by_supervisor"],
              "user_and_topic_isolation": new["other_user_recall_count"] == new["unrelated_recall_count"] == 0,
              "persistent_and_current_sources_separate": new["persisted_after_reopen"] and new["current_source_urls_unchanged"],
              "disabled_mode_no_database": old["disabled_database_absent"]}
    return {"passed": all(checks.values()), "checks": checks, "rows": rows,
            "scope": "actual compiled main graph + SQLite; fixed model, no external API; lexical relevance only"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="可选结果路径；已存在则拒绝覆盖")
    args = parser.parse_args()
    if args.output and args.output.exists():
        raise FileExistsError("Choose a fresh output path")
    with tempfile.TemporaryDirectory(prefix="research-memory-") as temporary:
        result = asyncio.run(experiment(Path(temporary)))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["passed"]:
        raise SystemExit(1)
