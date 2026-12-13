# Tool Runtime 代码讲解与验收记录

后续进展：本文保留首次 Tool Runtime 验收记录。最新真实研究基线与 HTTP MCP Manager 首版已完成，统一回归 72 项通过；分别见 research_baseline.md 与 mcp.md。下文“未验收”的描述应按当次记录时间理解。

验收日期：2026-12-12。范围为本地 Tool Runtime 及 Researcher 子图；本轮未调用真实 LLM、搜索 API 或远端 MCP。原运行时业务代码保持不变，补充了整图测试、前后对比脚本及验收文档。

## 1. 这次代码解决什么问题

模型负责选择工具与生成参数，Tool Runtime 负责把调用可靠地执行完并交回结果。Runtime 本身不制定研究计划，也不是另一个 Agent。

开发前 `researcher_tools` 直接访问 `tools_by_name[name]`；未知名称会在进入安全执行函数前抛出 KeyError。安全执行函数又把执行异常直接拼成字符串，无法稳定区分错误类型，且可能暴露异常中的敏感文本。批量工具直接通过 asyncio.gather 执行，缺少统一的批内并发限制和单次调用超时。

## 2. 按调用顺序理解源码

1. `deep_researcher.py::researcher` 继续负责调用模型，产出带 name、id、args 的 tool_calls。
2. `researcher_tools` 沿用 get_all_tools 收集现有工具，用配置创建 ToolRuntime，并调用 execute_many。Supervisor 子任务编排逻辑不变。
3. `runtime/runtime.py` 创建 Registry 与 Executor。execute_many 为每个调用创建任务，保留输入顺序；批次取消或发生无法转换的异常时，取消并等待其他任务退出。
4. `tools/registry.py` 保存名称到 BaseTool 的映射，拒绝重复名和不支持的执行器。模型提供方的字典式原生工具规格不进入本地注册表。
5. `tools/executor.py` 的 `_valid_tool_call` 检查调用外层结构：名称和 ID 是非空字符串、args 是字典。它不重复实现工具参数 Schema。2026-12-12 精简时从单独 validator.py 合并到唯一使用点。
6. `tools/executor.py` 查找工具；未知工具返回 unknown_tool。取得 Semaphore 槽位后，通过 asyncio.wait_for 调用 BaseTool.ainvoke，完整传入 tool_call 和 RunnableConfig。工具参数校验及同步/异步适配由 LangChain 执行；因此注入调用 ID、回调配置及 artifact 能沿用原有机制。
7. Executor 将普通失败分类为 invalid_arguments、execution_error 或 timeout；不输出异常原文，不自动重试。CancelledError 继续向外传播，不能伪装成一个正常工具结果。
8. `tools/models.py` 的 ToolResult 保存内容、artifact、工具名、调用 ID、错误类别及 elapsed_ms。to_message 保留成功内容，将失败编码成 JSON，设置 ToolMessage.status，并附加 Runtime 元数据。
9. 节点把消息写回 researcher_messages，沿用原路由：继续 researcher，或进入 compress_research。

两个时间概念不同：timeout 从取得并发槽位后开始；elapsed_ms 从收到调用时开始，包含排队。并发数限制一个研究员的一个工具批次；它不是全局请求配额，也不限制工具内部自行发出的子请求数量。

## 3. 验收标准与证据

| 标准 | 怎么测试 | 什么才算通过 |
| --- | --- | --- |
| 原工具正常执行 | 调用真实 BaseTool 与 think_tool | 内容正确，ToolMessage.status 为 success |
| 未知工具不拖垮批次 | 同时提交未知工具和 think_tool | unknown_tool 可识别，正常工具仍成功，节点不抛 KeyError |
| 非法参数可识别 | 缺必填项、错误类型、非法调用外层 | 返回 invalid_arguments，不冒充成功 |
| 异常内容不直接外泄 | 工具主动抛出带虚构标记的异常 | execution_error，输出不含测试标记，调用次数为 1 |
| 保持调用契约 | 注入 call_id，转发 config，返回 artifact | 工具收到原始 ID/配置，消息保留 artifact 与 ID |
| 超时与槽位释放 | 慢 async 工具 finally 设置清理标记，再执行正常工具 | timeout、清理标记成立，后续工具成功 |
| 并发与排序 | 多个不同耗时工具，共享并发 2 | 峰值为 2，结果仍按提交顺序对应 ID |
| 父任务取消 | 取消包含执行中/排队任务的批次 | CancelledError 向外传播，执行中计数归零 |
| 原节点路由兼容 | 测试未完成、轮次上限、无工具调用、ResearchComplete | 继续或压缩路由与原设计一致 |
| 子图真实接入 | 固定模型回复，运行已编译 researcher_subgraph | 工具失败后继续研究，经 ResearchComplete 进入压缩并返回研究笔记 |
| 安装包包含新代码 | 构建 wheel、检查文件、解包到临时安装布局后用新进程导入 | 7 个 Runtime 文件存在，从解包位置导入成功，未包含 .env |
| 服务加载配置 | GET /ok 和助手 schemas | 200，Schema 包含两个新配置字段 |

固定模型回复的整图测试仍运行真实 LangGraph 子图、工具节点、Runtime、think_tool、结束标记和压缩节点；LLM 输出和压缩文本是测试夹具，不能用它证明模型推理能力或真实报告质量。

## 4. 如何复现

在仓库根目录打开 PowerShell，执行：

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\DeepResearch-Agent-Runtime\Scripts\python.exe -m pytest tests/unit/test_tool_runtime.py tests/integration/test_tool_runtime_workflow.py tests/test_structured_output.py -q --disable-warnings --junitxml=logs/tool-runtime-acceptance.xml
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/run_demo.py
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/verify_tool_runtime.py --baseline-ref be9e0f3
```

预期：pytest 无失败；demo 分别输出 ok=true、unknown_tool、invalid_arguments；对比脚本 all_passed=true。若任一断言不成立，进程退出码非 0，不按验收通过处理。

测试暂时关闭自动加载的外部 pytest 插件，不跳过测试。现有 26 条警告来自既有 Pydantic/LangGraph 弃用接口。

## 5. 本次实际结果

- Python 3.11.7；langgraph 1.2.25；langchain-core 1.9.0；pydantic 2.14.4；pytest 9.2.0。
- **35 passed, 26 warnings，15.28 秒**；其中 19 项 Runtime 单元/节点/整图用例，16 项此前的结构化输出回归。本次时间仅是一次本机测试时长，不是性能基准。
- 离线演示通过；健康检查 200；新配置 Schema 检查通过；wheel 的 7 个 Runtime 文件检查及正常解包安装布局下的独立导入通过。
- 旧代码基线：`be9e0f39bf25218b8069dcddb3543ed13c66493f`。脚本通过 git show 读取源码，仅提取旧 researcher_tools 与 execute_tool_safely 函数，使用当前相同依赖和相同工具夹具运行；不切分支、不覆盖工作区、不声称复现了整个历史环境。

| 相同受控样本 | 旧代码实际结果 | 新代码实际结果 |
| --- | --- | --- |
| 未知工具与正常工具同批提交 | KeyError，中断该节点 | unknown_tool，且正常工具成功 |
| 工具抛出带虚构敏感标记的异常 | 返回文本包含该标记 | 返回分类错误，不含该标记 |
| 4 个 async 工具，要求批内并发不超过 2 | 峰值 4 | 峰值 2，执行结束后活动计数归零 |

原始证据位于忽略提交的本地 logs 目录：tool-runtime-acceptance.xml、tool-runtime-comparison.json、tool-runtime-wheel-check.json。未来把工作区提交后，仍用上述固定 baseline-ref 复现，不能默认改用含有 Runtime 的新 HEAD 作为旧基线。

## 6. 验收结论与边界

Tool Runtime 首版的约定功能、错误边界、资源清理、Researcher 接入和打包均通过本地验收。代码位于新 runtime 包，真实工作流在 researcher_tools 接入，存在可执行前后对比证据，不只是创建了目录或包装一个 API。

仍未验收：完整真实联网搜索到最终报告、远端 MCP 生命周期、跨研究员全局限流、Token/费用或报告质量提升。同步线程及已触发的远端副作用不能被 asyncio 强制撤销；原生模型搜索不受本地工具执行限制。下一步是一个低预算、引用可核查的真实研究用例，再决定后续 MCP 改造。
