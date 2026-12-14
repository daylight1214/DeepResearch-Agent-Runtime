# Tool Runtime 架构与边界

当前已实施Tool Runtime、HTTP MCP Manager及压缩阶段上下文整理。上下文实现已归入runtime/context，manager.py准备资料，strategies.py执行压缩策略，__init__.py提供统一入口；旧顶层文件仅兼容导出，详见context_layout.md。完整输入预算仍为高级后续方向；Memory已有SQLite核心版，可观测性已有本地安全追踪核心版（见memory.md、observability.md），未创建空实现。MCP协议及短会话复用SDK，详见mcp.md。记忆状态和checkpointer应先复用或适配LangGraph现有能力，不能把规划目录当作完成证明。

## 调用链

```text
Researcher 模型生成 tool_calls
    → researcher_tools
    → ToolRuntime.execute_many
    → ToolRegistry 查找 BaseTool
    → ToolExecutor（参数交给 BaseTool 校验、并发槽位、超时）
    → BaseTool.ainvoke（原工具 / 现有 MCP 适配器返回的工具）
    → ToolResult
    → ToolMessage（保留 name、tool_call_id、content、artifact）
    → 原 researcher / compress_research 路由
```

Supervisor 的 `ConductResearch` 调度逻辑保持原样；它是研究子任务编排，本轮没有把它改成通用外部工具执行。

## 模块职责

| 文件 | 责任 |
| --- | --- |
| `deep_researcher.py` | 保留研究节点和路由，按职责导入辅助能力 |
| `runtime/tools/catalog.py` | 汇集研究标记、反思、搜索与MCP工具 |
| `runtime/tools/search.py` | 搜索提供方、Tavily预算、网页摘要及来源artifact |
| `runtime/mcp/loader.py`、`runtime/mcp/auth.py` | 工作流加载接入与原认证辅助；Manager仍管理多服务发现 |
| `model_utils.py`、`message_utils.py` | 模型凭据/超限与消息/日期辅助；不是Memory或完整预算 |
| `utils.py` | 原导入兼容入口，不再存放业务函数体；拆分验收见code_structure.md |
| `runtime/runtime.py` | 工作流调用入口、批次排序与取消清理 |
| `runtime/tools/registry.py` | 注册/查询现有 BaseTool、拒绝重复名；原生搜索字典规格由模型提供方执行 |
| `runtime/tools/executor.py` | `_valid_tool_call` 校验 name/id/args 外层结构；复用 BaseTool Schema 校验、转发 RunnableConfig、限制并发、执行超时、错误分类 |
| `runtime/tools/models.py` | 统一 ToolResult 和 ToolErrorCode，并转换为模型可消费的 ToolMessage |
| `runtime/context/manager.py` | 准备只读上下文、保留任务/请求参数/来源并精确去重 |
| `runtime/context/token_counter.py` | utf8_bytes_v1离线输入估算；未知多模态不冒充可计数，非精确提供方tokenizer |
| `runtime/context/strategies.py` | 有界压缩调用、输出协议检查及重试策略 |
| `runtime/context/__init__.py` | 上下文公共导入入口，不重复实现算法 |
| `runtime/memory/models.py`、`store.py`、`manager.py` | 研究记忆契约、SQLite持久化及用户隔离的主题检索；不替换checkpoint和MCP令牌Store |
| `runtime/observability/tracer.py`、`metrics.py` | 框架回调安全落盘、根/节点/模型/工具关联、Runtime结果补记及汇总 |

后续输入预算首版已接入压缩入口：readable/compact包装与可选调用前估算保护，默认兼容，超限明确失败。尚未覆盖模型总窗口、全节点预算或自动分块，实验/配置/限制见[input_budget.md](input_budget.md)。

记忆核心版已接入：研究简述后检索给Supervisor参考，报告成功校验后保存节选，默认关闭；历史URL不加入本次来源账本。演示/边界见[memory.md](memory.md)。

## 协议与策略

- 保留成功工具的原始内容形态及 artifact；不把每个成功结果强行包成 JSON。
- 失败返回 `unknown_tool`、`invalid_arguments`、`execution_error` 或 `timeout`，设置 ToolMessage.status 为 error；不将异常原文、凭据或输入参数写入错误消息。
- tool_call_id 用于关联模型请求与工具结果；`additional_kwargs.runtime` 保存错误类别和包含排队时间的 elapsed_ms。这不是完整追踪系统，也不包含 Token/费用指标。
- `TOOL_TIMEOUT_SECONDS` 默认 60 秒，仅计算取得并发槽位后的调用时间；`TOOL_MAX_CONCURRENCY` 默认 5，作用域是一个研究员的一个工具批次，不是跨研究员、跨进程的全局限流。
- 不自动重试，避免重复执行写入或其他有副作用的操作。重试策略需要未来由工具显式声明安全条件。
- async 工具超时或任务取消时等待取消清理；同步工具由 LangChain 放在线程中执行，超时不能强行终止该线程或撤销远端已发生的副作用。
- BaseTool 的 handle_tool_error / handle_validation_error 若自行吞掉异常并返回错误 ToolMessage，运行时保留失败状态并归类为 execution_error，不能从已处理的结果反推原始异常类型。
- 原生 OpenAI/Anthropic 搜索在模型 API 内运行，不受本地工具超时/并发配置控制。

## 验证与演示

使用项目虚拟环境，执行：

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
python -m pytest tests/unit/test_tool_runtime.py tests/integration/test_tool_runtime_workflow.py tests/test_structured_output.py -q --disable-warnings
python scripts/run_demo.py
```

上述测试和演示不调用 LLM、搜索 API 或远端 MCP，不产生 API 费用。集成测试接入实际 `researcher_tools` 节点、`think_tool` 与 `ResearchComplete`，验证消息契约及路由。完整联网搜索到最终报告的基线仍需单独验收；不得由本地测试通过推断真实联网研究质量。

后续进展：真实联网研究基线已另行执行并通过约定功能检查，结果及压缩截断等限制见 research_baseline.md；MCP 真实本地 HTTP 验收见 mcp.md，不属于上述原 Tool Runtime 离线测试的证明范围。

2026-12-12 精简：单一使用点的 validator 合并入 executor；删除未使用的 `ToolRegistry.list_tools` 和生产代码的 `execute_tool_safely` 包装。历史实验通过 Git/快照提取旧函数，继续保留，不删除证据。统一入口、注册表、执行器、结果协议和 MCP 取消清理仍有实际职责，予以保留。来源与压缩修复详见 refinement_results.md。

2026-12-13 后续：仅在研究完成后的压缩入口新增compression_context.py，处理只读资料、请求参数及精确去重；实时Runtime仍收到原始tool_calls并返回ToolMessage。压缩输出新增协议拒绝，完整输入预算仍未实现，结果与代价见compression_context.md。
