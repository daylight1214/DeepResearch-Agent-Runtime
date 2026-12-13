"""以可控搜索返回值验证真实工具在外部调用前执行预算限制。"""

import asyncio

from open_deep_research.runtime.tools import search as search_tools


def test_search_budget_is_enforced_and_disclosed(monkeypatch):
    """不是只检查配置字段：实际断言搜索器收到的查询数和结果上限。"""
    observed = {}

    async def search(queries, **kwargs):
        observed.update(queries=queries, max_results=kwargs["max_results"])
        return [{"query": queries[0], "results": [{"url": "https://example.org/evidence", "title": "fixture",
                              "content": "evidence", "raw_content": None}]}]

    monkeypatch.setattr(search_tools, "tavily_search_async", search)
    monkeypatch.setattr(search_tools, "init_chat_model", lambda **kwargs: object())
    monkeypatch.setattr(search_tools, "with_validated_structured_output", lambda *args, **kwargs: object())
    result = asyncio.run(search_tools.tavily_search.ainvoke(
        {"queries": ["one", "two", "three"]},
        {"configurable": {"search_max_queries_per_call": 1, "search_max_results_per_query": 2}},
    ))
    assert observed == {"queries": ["one"], "max_results": 2}
    assert "executed 1 of 3" in result
    assert "https://example.org/evidence" in result
