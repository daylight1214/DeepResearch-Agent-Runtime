# 代码职责拆分、阅读顺序与验收

本轮是已有能力的结构整理，不是新增一个二开模块。先将压缩实现归入 `runtime/context`，再将原 `utils.py` 的 27 个函数和常量按职责搬移。工具描述、参数 Schema、函数体、默认值和主流程保持原有行为。没有新增依赖或付费 API 调用。

## 1. 哪些地方确实需要拆分

原 `utils.py` 同时处理搜索、网页摘要、工具组装、MCP 发现、OAuth 令牌、模型密钥、超限识别和消息裁剪。理解 MCP 时需要跳过搜索代码，修改认证时又容易把搜索测试的依赖替换位置弄混。这是职责混杂，不单是文件行数问题。

现在将它拆成六份实现，旧文件从 968 行缩为 88 行兼容入口：

| 实现位置 | 主要入口 | 职责与边界 |
| --- | --- | --- |
| `runtime/tools/catalog.py` | `get_all_tools`、`think_tool` | 决定向模型提供哪些工具；不负责超时与实际执行 |
| `runtime/tools/search.py` | `get_search_tool`、`tavily_search`、`summarize_webpage` | 搜索选择、预算、网页摘要与来源 artifact |
| `runtime/mcp/loader.py` | `load_mcp_tools` | 连接工作流配置与 MCP Manager，兼容旧单服务格式 |
| `runtime/mcp/auth.py` | `fetch_tokens`、`wrap_mcp_authenticate_tool` | 原有认证交换、存储和交互错误包装；不等于真实 OAuth 已验收 |
| `model_utils.py` | `get_api_key_for_model`、`is_token_limit_exceeded` | 模型凭据与超限辅助；静态上限表不是 Token 计数器 |
| `message_utils.py` | `get_notes_from_tool_calls`、`remove_up_to_last_ai_message` | 消息提取、旧超限裁剪与日期；不是 Memory Manager |

`deep_researcher.py` 保留节点和路由这条主线，仅修改辅助能力的导入。它较长，但节点围绕同一研究流程协作；现在继续拆成大量小文件会增加跨文件跳转，收益尚不充分。`configuration.py` 和 `state.py` 也继续保留统一定义，没有为了目录对称增加空类或空文件。

## 2. 与最初结构的关系

```text
src/open_deep_research/
├── deep_researcher.py              # 工作流节点与路由
├── configuration.py / state.py     # 配置与状态契约
├── model_utils.py / message_utils.py
├── source_policy.py               # 共享来源规则
├── structured_output.py            # 结构化结果验证
├── runtime/
│   ├── runtime.py                  # ToolRuntime 批次入口
│   ├── tools/
│   │   ├── catalog.py / search.py  # 工具组装与搜索实现
│   │   └── models.py / registry.py / executor.py
│   ├── mcp/
│   │   ├── loader.py / auth.py     # 工作流接入与原有认证
│   │   └── config.py / manager.py / adapter.py
│   └── context/
│       ├── manager.py              # 只读资料、请求参数、来源、精确去重
│       └── strategies.py           # 有界压缩及输出检查
└── utils.py / compression.py / compression_context.py
                                    # 旧路径兼容入口，没有第二套实现
```

总体遵循原设计的 `runtime/tools`、`runtime/mcp`、`runtime/context` 边界，按已实现职责增量落地。原计划的 `validator.py` 曾合入唯一使用它的 `executor.py`；未创建尚无实现的 `token_counter.py`、Memory 或 Observability 空目录。

`utils.py` 保留同一对象的显式别名，并保留旧实验所需的依赖命名空间。新代码直接导入职责模块。修改路径后，`function.__module__` 和源码定位会显示新文件；如果测试要替换搜索客户端，应 patch `runtime.tools.search.AsyncTavilyClient`，而不是旧兼容模块的同名属性。

## 3. 按真实调用链阅读

先看 `deep_researcher.researcher` 获取工具及请求模型，再跟随两条线：

```text
工具准备：get_all_tools
          ├── think_tool / ResearchComplete
          ├── get_search_tool → tavily_search
          └── load_mcp_tools → MCPManager.discover → auth 包装

工具执行：researcher_tools → ToolRuntime → registry / executor
          → BaseTool.ainvoke → ToolResult → ToolMessage → researcher

完成研究：compress_research → context.manager 准备只读资料
          → context.strategies 调用并验证压缩
          → Supervisor 汇总 → final_report_generation
```

要区分“工具准备”和“工具执行”：`catalog` 决定工具是否提供给模型，`registry` 在执行边界查找工具，`executor` 才处理参数、并发、超时与执行错误。MCP 发现出的工具也要经过同一 Runtime，而不是另写一套执行协议。

## 4. 怎样验收，证明了什么

| 验收层 | 实际结果 | 能证明的内容 |
| --- | --- | --- |
| 目录归位 | 174 项通过；新旧异常、函数别名及旧结果 pickle 测试通过 | 上下文迁移后的已覆盖行为与导入兼容 |
| utils 迁移静态核对 | 27 个函数/常量 AST 相同；工作流仅改导入；其余生产文件逐字节相同 | 没有在搬移过程中改写算法、提示词或参数 |
| 模型可见契约 | 两个工具的名称、描述、最终参数 Schema、response_format 相同 | 工具移动没有改变给模型看的调用接口 |
| 完整回归 | **177 passed, 37 warnings in 28.37s**，无失败/跳过 | 已覆盖正常、错误、取消、释放、来源、压缩及工作流接入行为 |
| wheel 独立导入 | 29 个项目模块均来自解包目录，主图加载成功，源码匹配 | 安装包完整，不依靠源码目录掩盖漏包问题 |
| 本地启动 | `/ok` 为 200；未认证助手接口为 403 | 新结构可启动，既有认证边界仍在 |

新增 `test_utils_import_compatibility.py` 三项：同一对象别名、旧入口真实组装并执行本地反思工具、历史 MCP 基线函数仍可从 Git 提取并运行。原搜索与 MCP 集成测试只调整依赖替换位置，关键断言未放宽。历史快照及实验原始记录没有改写。

其中 MCP 集成使用真实本地 HTTP 和 SDK，模型/搜索失败边界主要由可控替身验证。本轮没有重新做浏览器登录、远端 OAuth、真实完整研究或付费模型效果实验，不能由这 177 项推断所有外部服务和报告质量。

PowerShell 复现：

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\DeepResearch-Agent-Runtime\Scripts\python.exe -m pytest tests/unit tests/integration tests/test_structured_output.py -q --disable-warnings
# 需要本机拆分前快照及工具契约文件；不依赖外部 API。
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/verify_utils_layout.py
.\DeepResearch-Agent-Runtime\Scripts\python.exe -m pip wheel --no-index --no-deps --no-build-isolation --wheel-dir logs/utils-layout/wheel-reproduced .
```

证据位于 `logs/utils-layout/`：`ast-check.json`、`regression-final.xml`、`wheel-check.json`、`server-check.json`；上下文归位单独记录在 `docs/context_layout.md`。其收尾检查发现 `configuration.py` 仅补末尾换行，首次严格字节核对失败已保留，修正后的记录明确允许并列出这一格式差异，未将它写成完全相同。

本轮收益是实现位置明确、依赖可定位、旧入口兼容。没有测量理解速度或维护工时，不把行数下降解释成运行提速或 Token 节省。原模型实验的收益和代价仍按原文档范围解释。

提交前补充：清理了迁移源码继承的行尾空白，包括辅助函数文档字符串中的空白行。布局验证现只规范文档字符串的行尾空白再比较AST；其余字符串和业务节点不忽略，两个模型可见工具契约仍单独逐字比较。历史MCP基线的包装器比较采用相同格式边界。历史源码夹具保留原字节与hash，通过单文件Git属性标明归档空白例外；未修改真实实验快照或原始指标。
