"""比较拆分前快照和当前实现，证明本轮只移动职责、没有改动函数逻辑。

快照默认在 logs/utils-layout/baseline_source，仅包含源码与 pyproject。
它是本机实验材料，不随 Git 提交；可通过 --baseline 指向备份的快照。
"""

import argparse
import ast
import hashlib
import json
from pathlib import Path


GROUPS = {
    "runtime.tools.search": ["TAVILY_SEARCH_DESCRIPTION", "tavily_search", "tavily_search_async", "summarize_webpage", "get_search_tool", "anthropic_websearch_called", "openai_websearch_called", "get_tavily_api_key"],
    "runtime.tools.catalog": ["think_tool", "get_all_tools"],
    "runtime.mcp.auth": ["get_mcp_access_token", "get_tokens", "set_tokens", "fetch_tokens", "wrap_mcp_authenticate_tool"],
    "runtime.mcp.loader": ["load_mcp_tools"],
    "model_utils": ["is_token_limit_exceeded", "_check_openai_token_limit", "_check_anthropic_token_limit", "_check_gemini_token_limit", "MODEL_TOKEN_LIMITS", "get_model_token_limit", "get_config_value", "get_api_key_for_model"],
    "message_utils": ["get_notes_from_tool_calls", "remove_up_to_last_ai_message", "get_today_str"],
}


def normalize_docstring_whitespace(tree):
    """仅忽略文档字符串行尾空白；不忽略业务字符串或模型可见工具契约。"""
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant) and isinstance(node.body[0].value.value, str):
                value = node.body[0].value
                value.value = "\n".join(line.rstrip(" \t") for line in value.value.split("\n"))
    return tree


def definitions(path):
    """提取完整函数（含装饰器）和赋值，比较时不忽略描述、签名或常量。"""
    result = {}
    for node in normalize_docstring_whitespace(ast.parse(path.read_text(encoding="utf-8"))).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            result[node.name] = ast.dump(node, include_attributes=False)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    result[target.id] = ast.dump(node, include_attributes=False)
    return result


def workflow_ast(path):
    """工作流只允许调整 utils 职责模块的导入，节点、路由和模型参数均参与比较。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    moved = {"open_deep_research.utils", *("open_deep_research." + name for name in GROUPS)}
    tree.body = [node for node in tree.body if not (isinstance(node, ast.ImportFrom) and node.module in moved)]
    return ast.dump(tree, include_attributes=False)


def verify(baseline, output):
    """输出逐项证据，任何一项失败均以非零退出；不会调用外部模型或服务。"""
    package = Path("src/open_deep_research")
    before = definitions(baseline / package / "utils.py")
    owners = {name: module for module, names in GROUPS.items() for name in names}
    checks = {"all_old_definitions_accounted_for": set(before) == set(owners)}
    for module, names in GROUPS.items():
        current = definitions(package / (module.replace(".", "/") + ".py"))
        checks[module] = set(current) == set(names) and all(current[name] == before[name] for name in names)
    checks["facade_has_no_duplicate_definitions"] = not definitions(package / "utils.py")
    workflow = package / "deep_researcher.py"
    checks["workflow_only_imports_changed"] = workflow_ast(baseline / workflow) == workflow_ast(workflow)
    untouched = [path for path in baseline.rglob("*") if path.is_file()
                 and path.relative_to(baseline) not in [package / "utils.py", workflow]]
    checks["other_production_files_identical"] = all(path.read_bytes() == path.relative_to(baseline).read_bytes() for path in untouched)
    # 工具描述和最终模型可见参数也须相同，不能只用 AST 相等推断 SDK 适配结果。
    from open_deep_research.runtime.tools import catalog, search

    contracts = {}
    for name, item in [("think_tool", catalog.think_tool), ("tavily_search", search.tavily_search)]:
        contracts[name] = {"name": item.name, "description": item.description,
                           "schema": item.tool_call_schema.model_json_schema(), "response_format": item.response_format}
    expected = json.loads((baseline.parent / "tool-contracts-before.json").read_text(encoding="utf-8"))
    checks["model_visible_tool_contracts_identical"] = contracts == expected
    hashes = {str(path).replace("\\", "/"): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in package.rglob("*.py")}
    result = {"passed": all(checks.values()), "checks": checks, "moved_symbols": len(owners), "source_sha256": hashes}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "source_sha256"}, ensure_ascii=False))
    if not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=Path("logs/utils-layout/baseline_source"))
    parser.add_argument("--output", type=Path, default=Path("logs/utils-layout/ast-check.json"))
    args = parser.parse_args()
    verify(args.baseline, args.output)
