"""职责拆分的兼容验收：旧入口同一对象，工具组装和历史基线仍可运行。"""

import asyncio
import importlib
import inspect

from open_deep_research import utils
from open_deep_research.runtime.tools import catalog


def test_old_entry_points_alias_actual_implementations():
    """逐个核对定义归属，防止旧入口残留第二套实现或包装函数。"""
    for name in ["model_utils", "message_utils", "runtime.tools.search",
                 "runtime.tools.catalog", "runtime.mcp.auth", "runtime.mcp.loader"]:
        module = importlib.import_module("open_deep_research." + name)
        for symbol, value in vars(module).items():
            if inspect.isfunction(value) and value.__module__ == module.__name__:
                assert getattr(utils, symbol) is value
    assert utils.think_tool is catalog.think_tool
    assert utils.tavily_search is importlib.import_module("open_deep_research.runtime.tools.search").tavily_search


def test_legacy_catalog_entry_still_assembles_executable_tools():
    """从旧路径调用到新组装器，真实执行本地反思工具；没有模型或网络请求。"""
    tools = asyncio.run(utils.get_all_tools({"configurable": {"search_api": "none", "mcp_servers": [], "mcp_config": None}}))
    assert [tool.name for tool in tools] == ["ResearchComplete", "think_tool"]
    assert tools[1] is catalog.think_tool
    assert tools[1].invoke({"reflection": "继续核查来源"}) == "Reflection recorded: 继续核查来源"


def test_historical_mcp_baseline_can_still_compile_and_run():
    """旧认证包装器从新定义位置做 AST 校验，原 Git 基线仍可重放空配置。"""
    from scripts.benchmark_mcp import baseline_loader

    loader, source_hash = baseline_loader()
    assert len(source_hash) == 64
    assert asyncio.run(loader({}, set())) == []
