"""用相同受控样本对比 Git 旧函数与当前工具执行逻辑，不调用外部 API。"""

import argparse
import ast
import asyncio
import json
import platform
import subprocess
from pathlib import Path

from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from open_deep_research import deep_researcher
from open_deep_research.runtime import ToolRuntime
from open_deep_research.utils import think_tool


def git(*args):
    """只读 Git 中的源码和提交标识，不切分支、不覆盖工作区。"""
    return subprocess.check_output(["git", *args], text=True, encoding="utf-8")


async def compare(ref):
    """只加载旧版两个函数，比较未知工具、异常保护和批内并发三个行为。"""
    commit = git("rev-parse", ref).strip()
    source = git("show", f"{commit}:src/open_deep_research/deep_researcher.py")
    # 仅提取目标函数，避免执行旧模块顶层初始化；这不是复原整个历史环境。
    functions = [node for node in ast.parse(source).body if isinstance(node, ast.AsyncFunctionDef)
                 and node.name in {"execute_tool_safely", "researcher_tools"}]
    if len(functions) != 2 or any("ToolRuntime" in ast.unparse(node) for node in functions):
        raise ValueError("Choose a baseline commit from before Tool Runtime development.")
    baseline = dict(vars(deep_researcher))
    # 以相同依赖运行旧函数，让差异主要来自执行边界，而非依赖版本不同。
    exec(compile(ast.Module(body=functions, type_ignores=[]), "<git-baseline>", "exec"), baseline)
    checks = []

    async def tools(_):
        return [think_tool]

    baseline["get_all_tools"] = tools
    original_tools = deep_researcher.get_all_tools
    try:
        # 用本地工具替换工具发现，保证样本固定且没有搜索/API 费用。
        deep_researcher.get_all_tools = tools
        state = {"researcher_messages": [AIMessage(content="", tool_calls=[
            {"name": "unknown", "args": {}, "id": "bad"},
            {"name": "think_tool", "args": {"reflection": "Evidence plan"}, "id": "good"},
        ])], "tool_call_iterations": 1}
        old_error = None
        try:
            await baseline["researcher_tools"](state, {})
        except KeyError:
            old_error = "KeyError"
        current = await deep_researcher.researcher_tools(state, {})
        messages = current.update["researcher_messages"]
        new_error = json.loads(messages[0].content)["error"]["code"]
        checks.append({"case": "unknown_tool_isolated", "baseline": old_error,
                       "current": new_error, "sibling_succeeded": messages[1].status == "success",
                       "passed": old_error == "KeyError" and new_error == "unknown_tool"
                       and messages[1].status == "success"})

        # 这是虚构标记而非真实密钥，用于判断异常原文是否直接外泄。
        marker = "DUMMY_CREDENTIAL_FOR_ACCEPTANCE_ONLY"

        @tool
        async def fail() -> str:
            # 下方英文 docstring 是工具的实际描述，补注释时保留其原内容。
            """Simulate an exception containing sensitive-looking fixture text."""
            raise RuntimeError(marker)

        old = await baseline["execute_tool_safely"](fail, {}, {})
        new = await ToolRuntime([fail]).execute({"name": "fail", "id": "failure", "args": {}})
        checks.append({"case": "exception_redaction", "baseline_exposes_marker": marker in old,
                       "current_exposes_marker": marker in new.to_message().model_dump_json(),
                       "passed": marker in old and marker not in new.to_message().model_dump_json()
                       and new.error_code.value == "execution_error"})

        active = peak = 0
        # 计数实际同时进入工具的协程，不能用总耗时猜测并发控制是否有效。

        @tool
        async def measured() -> str:
            # 工具描述保持原样；active 在 finally 中减少，以验证退出后的清理。
            """Measure simultaneous async tool executions."""
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            try:
                await asyncio.sleep(0.02)
                return "ok"
            finally:
                active -= 1

        async def measured_tools(_):
            return [measured]

        baseline["get_all_tools"] = measured_tools
        deep_researcher.get_all_tools = measured_tools
        state = {"researcher_messages": [AIMessage(content="", tool_calls=[
            {"name": "measured", "args": {}, "id": f"call-{i}"} for i in range(4)
        ])], "tool_call_iterations": 1}
        await baseline["researcher_tools"](state, {})
        old_peak = peak
        peak = 0
        await deep_researcher.researcher_tools(state, {"configurable": {"tool_max_concurrency": 2}})
        checks.append({"case": "batch_concurrency", "baseline_peak": old_peak,
                       "current_peak": peak, "configured_limit": 2,
                       "passed": old_peak == 4 and peak == 2 and active == 0})
    finally:
        # 测试夹具也要恢复现场，即使中途断言或执行失败也不能污染后续调用。
        deep_researcher.get_all_tools = original_tools
    return {"baseline_commit": commit, "python_version": platform.python_version(),
            "uses_external_apis": False, "checks": checks,
            "all_passed": all(check["passed"] for check in checks)}


def main():
    """写入 JSON 证据；任一验收条件不满足时，以非零退出码报告失败。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-ref", default="HEAD")
    parser.add_argument("--output", default="logs/tool-runtime-comparison.json")
    args = parser.parse_args()
    report = asyncio.run(compare(args.baseline_ref))
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["all_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
