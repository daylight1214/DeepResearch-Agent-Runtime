"""不调用外部 API 的离线演示：执行真实 think_tool 并展示两类可识别失败。"""

import asyncio
import json

from open_deep_research.runtime import ToolRuntime
from open_deep_research.utils import think_tool


async def main():
    """提交正常、未知工具、缺少必填参数三种调用，打印结果并验证预期。"""
    runtime = ToolRuntime([think_tool], timeout_seconds=5, max_concurrency=2)
    results = await runtime.execute_many([
        # 工具说明与参数 Schema 沿用原工具，只替换统一执行入口。
        {"name": "think_tool", "id": "demo-success",
         "args": {"reflection": "Identify the evidence needed before searching."}},
        {"name": "missing_tool", "id": "demo-unknown", "args": {}},
        {"name": "think_tool", "id": "demo-invalid", "args": {}},
    ])
    for result in results:
        print(json.dumps({
            "tool": result.tool_name, "call_id": result.tool_call_id,
            "ok": result.ok,
            "error_code": result.error_code.value if result.error_code else None,
            "elapsed_ms": round(result.elapsed_ms, 2),
        }))
    # 演示必须验证结果；仅打印三行输出不能证明功能正确。
    assert [r.ok for r in results] == [True, False, False]


if __name__ == "__main__":
    asyncio.run(main())
