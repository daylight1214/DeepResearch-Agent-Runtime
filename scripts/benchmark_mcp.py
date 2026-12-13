"""以真实本地 HTTP 重放 MCP 改造前后行为；不调用模型或外部服务。

旧版只从 Git 提取 load_mcp_tools 函数，不切换工作树。共享当前依赖与
Configuration/认证包装器，使比较集中在发现、路由和执行边界。
"""

import argparse
import ast
import asyncio
import hashlib
import importlib.metadata
import json
import logging
import platform
import runpy
import socket
import statistics
import subprocess
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from langchain_mcp_adapters.client import MultiServerMCPClient

from open_deep_research import utils
from open_deep_research.runtime import ToolRuntime
from open_deep_research.runtime.mcp import MCPManager, MCPServerConfig

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "be9e0f39bf25218b8069dcddb3543ed13c66493f"
local_mcp_server = runpy.run_path(str(ROOT / "scripts/run_mcp_demo.py"))["local_mcp_server"]


def git(*args):
    """读取 Git 证据，不修改索引或工作树。"""
    return subprocess.check_output(["git", *args], cwd=ROOT).decode("utf-8").strip()


def baseline_loader():
    """仅编译旧函数；其依赖沿用当前模块，避免导入旧模块触发全局副作用。"""
    source = git("show", f"{BASELINE}:src/open_deep_research/utils.py")
    tree = ast.parse(source)
    # 认证包装器必须与基线相同，才能把它作为共享依赖而不悄悄替换旧行为。
    wrapper = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "wrap_mcp_authenticate_tool")
    current_tree = ast.parse((ROOT / "src/open_deep_research/runtime/mcp/auth.py").read_text(encoding="utf-8"))
    current_wrapper = next(n for n in current_tree.body if isinstance(n, ast.FunctionDef) and n.name == wrapper.name)
    # 允许清理迁移后辅助函数的文档字符串行尾空白；业务 AST 仍必须相同。
    # 工具给模型看的描述及参数另由布局验收逐字比较，不在这里放宽。
    if __package__:
        from .verify_utils_layout import normalize_docstring_whitespace
    else:
        from verify_utils_layout import normalize_docstring_whitespace
    if ast.dump(normalize_docstring_whitespace(wrapper), include_attributes=False) != ast.dump(normalize_docstring_whitespace(current_wrapper), include_attributes=False):
        raise RuntimeError("共享认证包装器与基线不同，需先审查兼容性")
    node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "load_mcp_tools")
    namespace = dict(vars(utils))
    exec(compile(ast.Module(body=[node], type_ignores=[]), "<baseline-load_mcp_tools>", "exec"), namespace)
    return namespace["load_mcp_tools"], hashlib.sha256(ast.get_source_segment(source, node).encode()).hexdigest()


def correct_content(content):
    """严格检查协议文本值，避免用子串判断把错误消息中的数字误算成功。"""
    return isinstance(content, list) and any(
        isinstance(block, dict) and block.get("type") == "text" and block.get("text") == "3"
        for block in content
    )


async def closed(mcp):
    """私有 session 表仅作测试观测；计时外等待清理，不影响产品实现。"""
    deadline = time.perf_counter() + 3
    while mcp.session_manager._server_instances and time.perf_counter() < deadline:
        await asyncio.sleep(0.005)
    return not mcp.session_manager._server_instances


async def old_discover(loader, url):
    """旧格式 root+/mcp 与新格式完整 endpoint 指向同一服务、同一白名单。"""
    return await loader({"configurable": {"mcp_config": {
        "url": url.removesuffix("/mcp"), "tools": ["add"], "auth_required": False,
    }}}, set())


async def measure(version, scenario, loader, servers, dead_url):
    """执行一个完整发现/调用单元；返回真实耗时、路由和协议清理证据。"""
    before = [(obs.initializes, obs.deletes) for _, obs, _ in servers]
    statuses, tool_names, calls = [], [], []
    start = time.perf_counter()
    if scenario == "unavailable":
        urls = [dead_url]
    elif scenario == "healthy":
        urls = [servers[0][0]]
    elif scenario == "collision":
        urls = [server[0] for server in servers]
    else:
        urls = [servers[0][0], dead_url]
    if version == "sdk_gather_reference":
        # 原仓库未提供多服务；这是 SDK 默认 gather 的独立参考，不冒充旧入口。
        try:
            tools = await MultiServerMCPClient({f"s{i}": {
                "url": url, "transport": "streamable_http",
            } for i, url in enumerate(urls)}).get_tools()
            tool_names = [tool.name for tool in tools]
        except Exception:
            statuses = [{"status": "exception", "error_codes": ["sdk_exception"]}]
    elif version == "old":
        tools = []
        for url in urls:
            tools.extend(await old_discover(loader, url))
        # 与原 researcher_tools 的字典按工具名路由方式相同；第二服务覆盖第一服务。
        routed = {tool.name: tool for tool in tools}
        tool_names = list(routed)
        if scenario != "unavailable":
            for index, tool in enumerate(routed.values()):
                output = await tool.ainvoke({"value": 2})
                calls.append({"name": tool.name, "ok": correct_content(output), "output": output})
    else:
        report = await MCPManager([
            MCPServerConfig(name=f"s{i}", url=url, tools=["add"])
            for i, url in enumerate(urls)
        ], discovery_timeout=1).discover()
        statuses = [asdict(status) for status in report.statuses]
        tool_names = [tool.name for tool in report.tools]
        runtime = ToolRuntime(report.tools)
        for tool in report.tools:
            output = await runtime.execute({"name": tool.name, "args": {"value": 2}, "id": tool.name})
            calls.append({"name": tool.name, "ok": output.ok and correct_content(output.content), "output": output.content})
    elapsed = (time.perf_counter() - start) * 1000
    sessions_empty = [await closed(mcp) for _, _, mcp in servers]
    protocol = [{"initialize": obs.initializes - init, "delete": obs.deletes - delete,
                 "sessions_empty": empty}
                for (_, obs, _), (init, delete), empty in zip(servers, before, sessions_empty)]
    return {"scenario": scenario, "version": version, "elapsed_ms": elapsed,
            "tool_names": tool_names, "retained_routes": len(tool_names), "calls": calls,
            "statuses": statuses, "protocol": protocol,
            "call_success": bool(calls) and all(call["ok"] for call in calls)}


async def main(rounds, output_dir):
    """交替执行顺序并逐条落盘；异常中止时仍保留此前轮次原始记录。"""
    if rounds < 10:
        raise ValueError("正式实验至少需要 10 轮")
    # 重跑必须使用新目录，避免把已引用的历史指标和失败样本覆盖掉。
    if any((output_dir / name).exists() for name in ["raw.jsonl", "summary.json"]):
        raise FileExistsError("Existing experiment evidence is preserved; choose a fresh --output-dir")
    loader, function_hash = baseline_loader()
    output_dir.mkdir(parents=True, exist_ok=True)
    code_paths = [Path(__file__).relative_to(ROOT), Path("scripts/run_mcp_demo.py"),
                  Path("src/open_deep_research/utils.py"), Path("src/open_deep_research/configuration.py")]
    code_paths.extend(path.relative_to(ROOT) for path in (ROOT / "src/open_deep_research/runtime").rglob("*.py"))
    metadata = {"type": "metadata", "started_at_utc": datetime.now(timezone.utc).isoformat(), "baseline_commit": git("rev-parse", BASELINE),
                "working_head": git("rev-parse", "HEAD"), "python": platform.python_version(),
                "dependencies": {name: importlib.metadata.version(name) for name in ["mcp", "langchain-mcp-adapters", "langchain-core", "uvicorn"]},
                "baseline_function_sha256": function_hash,
                "code_sha256": {str(path).replace("\\", "/"): hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in code_paths},
                "rounds": rounds, "input": {"tools": ["add"], "args": {"value": 2}, "expected": 3,
                "auth_required": False, "discovery_timeout_new_seconds": 1},
                "compatibility": "旧函数使用当前Configuration和未改动认证包装器；旧root+/mcp与新endpoint相同；同SDK版本。",
                "timing": "发现+路由构建+调用；不含服务启动和额外session清理观测；无预热，第一轮保留。"}
    rows = []
    with (output_dir / "raw.jsonl").open("w", encoding="utf-8") as stream:
        stream.write(json.dumps(metadata, ensure_ascii=False) + "\n")
        async with local_mcp_server() as first, local_mcp_server() as second:
            # 保持端口已绑定但不监听，得到稳定的本地拒绝连接，防止其他进程抢占端口。
            with socket.socket() as unavailable:
                unavailable.bind(("127.0.0.1", 0))
                dead_url = f"http://127.0.0.1:{unavailable.getsockname()[1]}/mcp"
                metadata["resolved_endpoints"] = {"s0": first[0], "s1": second[0], "unavailable": dead_url}
                stream.write(json.dumps({"type": "endpoints", **metadata["resolved_endpoints"]}) + "\n")
                for scenario in ["healthy", "unavailable", "collision", "mixed_failure"]:
                    versions = ["sdk_gather_reference", "new"] if scenario == "mixed_failure" else ["old", "new"]
                    for round_id in range(rounds):
                        order = versions if round_id % 2 == 0 else versions[::-1]
                        for position, version in enumerate(order):
                            row = await measure(version, scenario, loader, [first, second], dead_url)
                            row.update(round=round_id + 1, order=order, position=position)
                            rows.append(row)
                            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                            stream.flush()
    groups = {}
    for scenario in sorted({row["scenario"] for row in rows}):
        for version in sorted({row["version"] for row in rows if row["scenario"] == scenario}):
            group = [row for row in rows if row["scenario"] == scenario and row["version"] == version]
            times = [row["elapsed_ms"] for row in group]
            groups[f"{scenario}/{version}"] = {"n": len(group), "p50_ms": statistics.median(times),
                "min_ms": min(times), "max_ms": max(times),
                "call_success_rounds": sum(row["call_success"] for row in group),
                "retained_routes": [row["retained_routes"] for row in group],
                "diagnostic_rounds": sum(any(status.get("error_codes") for status in row["statuses"]) for row in group),
                "initialize_total": sum(p["initialize"] for row in group for p in row["protocol"]),
                "delete_total": sum(p["delete"] for row in group for p in row["protocol"]),
                "all_sessions_empty": all(p["sessions_empty"] for row in group for p in row["protocol"])}
    # 这些断言验证实验夹具和证据一致性，不把故障注入的预期失败伪装为工具成功率。
    checks = {
        "healthy_calls_all_correct": all(row["call_success"] for row in rows if row["scenario"] == "healthy"),
        "healthy_each_two_sessions": all(row["protocol"][0]["initialize"] == row["protocol"][0]["delete"] == 2 for row in rows if row["scenario"] == "healthy"),
        "all_sessions_empty": all(p["sessions_empty"] for row in rows for p in row["protocol"]),
        "unavailable_old_empty_no_diagnostic": all(not row["tool_names"] and not row["statuses"] for row in rows if row["scenario"] == "unavailable" and row["version"] == "old"),
        "unavailable_new_diagnostic": all(row["statuses"][0]["error_codes"] in [("timeout",), ("unavailable",)] for row in rows if row["scenario"] == "unavailable" and row["version"] == "new"),
        "collision_old_one_route": all(row["retained_routes"] == 1 and [p["initialize"] for p in row["protocol"]] == [1, 2] for row in rows if row["scenario"] == "collision" and row["version"] == "old"),
        "collision_new_two_routes": all(row["retained_routes"] == 2 and row["call_success"] and [p["initialize"] for p in row["protocol"]] == [2, 2] for row in rows if row["scenario"] == "collision" and row["version"] == "new"),
        "mixed_new_healthy_retained": all(row["retained_routes"] == 1 and row["call_success"] and row["statuses"][1]["error_codes"] for row in rows if row["scenario"] == "mixed_failure" and row["version"] == "new"),
    }
    summary = {"metadata": metadata, "groups": groups, "checks": checks, "all_checks_passed": all(checks.values()),
               "limitations": ["单机回环微基准，无LLM/外部网络/OAuth；不外推生产成功率或研究质量。",
                               "故障场景耗时受失败处理不同影响，不用作加速声明。",
                               "重名场景旧入口分别加载后按原字典路由合并，是受控扩展；原仓库不支持一次加载两服务。",
                               "SDK gather参考不等于原仓库实现；两服务结果相同，路由证据以各服务协议计数区分。"]}
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(groups, ensure_ascii=False, indent=2))
    if not all(checks.values()):
        raise RuntimeError("实验断言失败，请检查summary和每轮原始记录")


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "logs/experiments/mcp")
    args = parser.parse_args()
    asyncio.run(main(args.rounds, args.output_dir))
