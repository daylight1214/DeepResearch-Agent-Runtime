# 源码学习与二次开发进度

更新时间：2026-12-13
项目：DeepResearch-Agent-Runtime（`open_deep_research`）

> 本文件是持续维护的交接记录。状态标记：[x] 已确认；[ ] 尚未完成或尚无验证证据。不要仅因文档里写过一个计划，就将其勾选为已完成。

## 1. 已确认的历史进度

- [x] 明确 Agent 开发为实习主方向，Java 后端为备用。
- [x] 选定第一个 Python Multi-Agent Deep Research 项目，采用复现、理解源码、二次开发路线。
- [x] 已建立个人仓库 DeepResearch-Agent-Runtime 并成功推送。
- [x] 已开展分章节源码学习，历史对话至少推进至第五章。
- [x] 2026-12-11 用户自述已基本读完第一个项目源码。
- [x] 已规划五个开发方向：Tool Runtime、MCP Manager、Context Manager、Memory Manager、Reliability & Observability。
- [x] 已明确先建立复现基线；之后正式启动 Tool Runtime。

**说明：** 本次交接没有拿到前五章逐章原始笔记、实际源码和完整运行日志，所以不能恢复每章的确切标题、结论或逐文件学习情况，也不能把“基本读完”理解成已经通过完整跑通和测试。无需强制用户从第一章重学；建立基线时只补充对当前任务有影响的源码知识及实际调用链。

## 2. 当前阶段：压缩上下文首版验收，目录与辅助职责已整理

Runtime/MCP及压缩上下文首版保留；上下文已归入runtime/context，utils按六类职责拆分且保留旧入口，最新完整回归177项通过，wheel独立导入及本地启动通过，本轮结构整理没有新增付费请求。此前最终14次固定节点实验、29次真实模型请求，重复压缩输入2499→1011；短历史开销增加，投影额外语义收益未证实。完整输入预算/Memory未实现，历史失败保留。结构/学习说明见code_structure.md，实验见compression_context.md；累计二开尚需按实际Git日志保存阶段成果。

### 2.1 基线核查清单

- [x] 已核对Git分支及工作区，保留用户改动；远程推送未执行，仓库身份见PROJECT_CONTEXT。
- [x] 已核对README、LICENSE、依赖、环境样例、入口及包根。
- [x] 已确认项目虚拟环境、启动方式及pytest命令。
- [x] 已整理主图/子图、工具、压缩、来源状态与报告调用链，见architecture.md、refinement_results.md。
- [x] 已核对BaseTool、旧MCP和状态/裁剪入口；未将新来源状态称为长期记忆实现。
- [x] 已执行真实研究基线及两轮配对实验，命令、失败、报告和用量均记录。
- [x] 最新离线/本地HTTP完整回归177项通过；原完整研究、固定资料基线及五组压缩对照分别留档，不混为一个成功率。
- [x] 确认并完成 researcher_tools 工具执行边界的 Tool Runtime 接入；保留 Supervisor 调度。
- [x] 更新本文件及必要的项目上下文，不对尚未实际完成的任务打勾。

### 2.2 当前核查结果（历史明细另见任务记录）

| 记录项 | 当前内容 |
| --- | --- |
| 核查日期 | 2026-12-13 |
| 分支 / commit | main；HEAD be9e0f39bf25218b8069dcddb3543ed13c66493f，二开仍在工作区未提交；不能只用HEAD代表当前源码 |
| 实际上游及许可证 | README为LangChain Open Deep Research，LICENSE为MIT、Copyright (c) 2025 LangChain |
| Python 与依赖管理 | pyproject要求>=3.10；实际项目虚拟环境Python3.11.7，使用DeepResearch-Agent-Runtime/Scripts/python.exe |
| 实际包根目录 | `src/open_deep_research/`；新增 `runtime/` 与 `runtime/tools/`，wheel 打包检查通过 |
| 研究入口 | `langgraph.json` 中的 `deep_researcher.py:deep_researcher` |
| 主要 Supervisor / Researcher 或实际等价节点 | 主图澄清/简述→Supervisor子图→Researcher子图→压缩→报告，均在deep_researcher.py |
| 工具调用入口与结果结构 | `researcher_tools` → ToolRuntime → BaseTool；ToolResult 转回 ToolMessage，保留调用 ID、内容与 artifact |
| 原有上下文 / 记忆能力 | LangGraph状态与reducers；服务使用in-memory runtime/persistence。长期记忆未实现，checkpointer/store未做全面验收 |
| 原有 MCP / 日志 / 测试能力 | 旧单HTTP加载入口保留兼容；新增Manager/Runtime测试与回调实验证据，详见mcp.md、benchmark_results.md |
| 最小运行命令及结果 | langgraph dev --host 127.0.0.1 --port 2024 --no-browser --no-reload；已重启、/ok=200。认证保留，未认证助手API为403 |
| 测试命令及结果 | 禁用pytest自动插件后执行tests/unit、tests/integration、tests/test_structured_output.py，最新177 passed；结构整理验证27个函数/常量AST相同、工具契约相同；此前最终14次条件运行和29次真实模型请求单独留档 |
| 外部依赖和本地阻塞 | 本轮DeepSeek/Tavily联网成功；受保护的HTTP Schema未重新验收登录，已独立检查本地图Schema |
| Tool Runtime 改造切入点 | researcher_tools→ToolRuntime.execute_many；未使用的execute_tool_safely已删除，历史Git/快照实验保留 |

## 3. 五个模块的进度

每个模块独立记账，只有代码、接入和相关验证真实完成才更新对应状态。

| 模块 | 当前状态 | 下一件事 |
| --- | --- | --- |
| Tool Runtime | 首版已实现，离线及真实研究用例均已执行 | 按业务场景扩展适配，保持取消与错误边界 |
| MCP Manager | HTTP 首版实现，真实本地协议及原加载入口验收通过 | 明确业务 MCP 服务后验收外部认证与权限，不宣称 OAuth 已完成 |
| Context Manager | 压缩阶段只读证据/精确去重/协议拒绝首版已接入；完整输入预算未实现 | 评估真实轨迹重复率与短历史开销，再配置策略及预算；不将投影额外语义收益写成已证明 |
| Memory Manager | 规划完成，实现待核查/启动 | 检查现有 checkpoint/store 与会话状态边界 |
| Reliability & Observability | 规划完成，实现待核查/启动 | 从最小 run/tool 追踪与失败测试逐步积累 |
| 整体演示与简历材料 | 待完成 | 有实际可验证成果后再整理 |

每项模块完成标准见 `PROJECT_CONTEXT.md`。如果基线显示原代码已经提供某项能力，则把该模块调整为补齐真实不足，并记录具体证据。

## 4. 下一条开发任务（可直接发送给 Codex）

> 先读取AGENTS.md、上下文和compression_context.md。压缩上下文首版已验收：重复输入2499→1011，但短历史816→1011，且去重单组更省；未证明投影额外语义收益。下一步请先定位真实研究的重复率和模型调用开销，再设计可配置策略及输入预算，明确哪些任务/来源/请求参数不能丢。用固定资料和真实轨迹分别评估，保留所有失败，避免凭小样本宣称普遍省钱或直接扩展Memory。

若用户改为指定业务MCP服务，则先明确权限/认证并做外部验收。完整Context/Memory仍是独立后续任务，不自动创建目录或空封装。

## 5. 后续任务记录模板

每结束一个开发任务，追加一条实际记录，并同步更新上方状态（不要填充未发生的操作）。

### 2026-12-12 — 恢复项目目标、说明模型用途与记录运行故障

- 已阅读：根目录 `AGENTS.md`、本文件及 `PROJECT_CONTEXT.md`；确认项目面向 Agent 应用开发实习作品，继续采用开源复现与增量二开的路线。
- 上一轮真实结果：DeepSeek 官方 `/models` 校验通过，四个配置均为 `deepseek:deepseek-flash`；结构化模型短调用及项目 `/runs/wait` 中文澄清请求通过，`/ok` 返回 200。已补充密钥读取分支的既有改动仍保留；本轮未新增模型调用。
- 当前故障：用户实际输入“你是谁”后，日志记录 `deep_researcher.py:104` 访问 `response.need_clarification` 时抛出 `AttributeError`，说明结构化解析返回了 `None`。现有模型调用重试不覆盖调用完成后才发生的该属性访问异常。故障未修复，完整研究链路未验收，不将短调用通过视作稳定兼容。
- 源码核对：研究模型承担澄清、研究简述及 Supervisor/Researcher 调度；摘要模型在 Tavily 结果处理时调用；压缩模型整理研究员产出；报告模型生成最终报告。四类用途不等于四个 Agent 或四次固定调用。
- 界面：当前为托管 Studio，未发现仓库内的独立前端工程。已记录用户希望后续中文化；本轮不实施前端。
- 本轮实际改动：仅更新两份项目文档，保留用户未提交代码与导入文档。验证依据为源码检索、Git 状态、实际服务错误日志；无新增测试执行。
- 下一步：针对 DeepSeek 结构化输出的正常、空结果及不合规结果建立回归用例，修复后验收最小联网研究链路，再开始 Tool Runtime 与后续中文演示界面。

### 2026-12-12 — 修复结构化输出空结果导致的崩溃

- 原因：工具结构化解析可能返回 `None` 而不抛异常，原 `.with_retry()` 直接放行；节点随后读取属性时才报错，超出了原重试范围。
- 实际修改：新增 `src/open_deep_research/structured_output.py`，统一验证 Pydantic 结果；当未得到结构化对象时，从最终响应的 JSON 文本/文本块进行严格 JSON 解析并校验相同 Schema。空结果、非法 JSON 和缺失字段触发有限重试，耗尽后给出不含原始文本的 `OutputParserException`，不读取 reasoning、不伪造字段。
- 接入位置：`deep_researcher.py` 的 `clarify_with_user` 和 `write_research_brief`；`utils.py` 的 Tavily 搜索结果摘要模型。保留既有 DeepSeek 密钥读取分支。
- 回归：新增 `tests/test_structured_output.py`，覆盖正常对象、无工具调用的 JSON/Markdown/文本块、空响应、非法 JSON、截断 JSON、字段缺失、模型异常、重试耗尽与消息脱敏、忽略 reasoning，以及澄清节点的两条路由。
- 验证命令：在 PowerShell 设置 `$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'` 后执行 `python -m pytest tests/test_structured_output.py -q`（使用项目虚拟环境）；结果 **16 passed, 26 warnings**，警告来自既有 Pydantic/LangGraph 弃用接口。相关四个 Python 文件 `py_compile` 及 `git diff --check` 通过。
- 实际集成验证：服务重启后 `/ok` 返回 200；通过 `/runs/wait` 连续 3 次发送“你是谁”，均收到中文回复；通过 `/runs/stream` 另验证 1 次，收到澄清节点更新，无错误事件。以上请求均在澄清后停止，没有运行完整研究或搜索。
- 限制：本修复处理输出协议与错误边界，不保证外部模型每次合规；全部重试失败仍会明确报错。完整搜索、研究简述及最终报告的真实联网链路尚未验收。
- 下一步：验收最小端到端研究任务；随后根据基线推进 Tool Runtime。

### 2026-12-12 — Tool Runtime 首版

- 用户授权：认可渐进目录方案后实施 Tool Runtime。本轮只创建 runtime 与 runtime/tools、单元/节点集成测试、离线演示和架构文档，其他模块不创建空实现。未修改记忆状态或重写 checkpointer。
- 原问题：researcher_tools 在保护边界之外直接索引工具名，未知工具导致 KeyError；错误被混入普通文本；并行工具没有统一超时和批内并发限制。
- 实现：ToolRegistry、外层调用验证、ToolExecutor、ToolResult、ToolRuntime。复用 LangChain BaseTool 参数 Schema、同步/异步适配及 RunnableConfig；分类未知工具、非法参数、执行异常与超时，保留成功内容、artifact、工具名和调用 ID，添加耗时元数据。
- 接入：researcher_tools 统一调用 execute_many；execute_tool_safely 作为兼容入口委托 Runtime；新增 TOOL_TIMEOUT_SECONDS=60 与 TOOL_MAX_CONCURRENCY=5。pyproject 显式声明新增子包，避免仅源码模式可用而安装包缺失。
- 策略：不自动重试有副作用工具；取消传播并清理批次任务。并发限制只作用于一个研究员的工具批次。同步线程与远端副作用无法由 asyncio 超时强行撤销。模型提供方原生搜索不受本地执行限制。
- 验证：`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` 下运行 `python -m pytest tests/unit/test_tool_runtime.py tests/integration/test_tool_runtime_workflow.py tests/test_structured_output.py -q --disable-warnings`，**34 passed, 26 warnings**（既有弃用接口）。新增 18 项覆盖失败、取消、超时、并发、artifact/配置/注入 ID 保留，以及真实 think_tool 与 ResearchComplete 节点接入。
- 演示：`python scripts/run_demo.py` 成功输出 success、unknown_tool、invalid_arguments 三种结果，不调用外部 API。构建 wheel 并核对全部 7 个 Runtime 文件；git diff --check 通过。
- 服务：已重启加载新模块，/ok 返回 200，助手 Schema 包含两个 Runtime 配置。日志位于 logs/tool-runtime.stdout.log 与对应 stderr.log。
- 限制和下一步：本轮没有执行完整联网研究到报告，不宣称真实研究质量、Token 或性能提升。先补齐该基线，再推进 MCP；实现边界及复现方式见 architecture.md。

### 2026-12-12 — Tool Runtime 流程验收与开发前后对比

- 本轮未修改 Runtime 业务逻辑；新增编译后的 Researcher 子图集成用例、scripts/verify_tool_runtime.py 和 docs/evaluation.md。
- 实际子图验收：固定模型回复 → 未知工具与真实 think_tool 混合调用 → 模型收到错误/成功 ToolMessage → ResearchComplete → compress_research → 返回研究笔记。真实 LLM 回复与真实搜索不在本次测试范围。
- 完整回归重新执行，最终 **35 passed, 26 warnings in 15.28s**，生成 logs/tool-runtime-acceptance.xml；其中 19 项 Runtime、16 项结构化输出测试。
- 与 Git 基线 be9e0f39bf25218b8069dcddb3543ed13c66493f 的两个旧函数在相同依赖与夹具下对比：未知工具由 KeyError 变为可识别错误且同批正常工具成功；异常虚构标记由暴露变为不暴露；4 个工具峰值并发由 4 变为配置要求的 2。对比脚本 all_passed=true，记录见 logs/tool-runtime-comparison.json。
- wheel 再次构建并验证 7 个新模块；按正常解包安装布局在独立 Python 进程中导入成功，.env 未入包。当前顶层是命名空间包，验收采用解包布局而非直接从 wheel ZIP 导入；结果见 logs/tool-runtime-wheel-check.json。
- 服务 /ok 为 200，助手 Schema 包含两个 Runtime 字段；git diff --check 通过。复现命令、源码讲解、验收标准及局限见 evaluation.md。
- 效果声明限于工程行为正确性，不声称提升真实研究质量、吞吐、Token 效率或生产成功率。下一步仍是补齐真实联网研究用例。

### 2026-12-12 — 补齐中文代码注释并固化后续要求

- 用户要求：本次及后续代码需要中文注释，方便学习。已在 AGENTS.md 增加明确规范，并同步到 PROJECT_CONTEXT.md。
- 范围：Runtime 7 个模块、结构化输出辅助模块、工作流接入点、配置、两个演示/验收脚本及三组测试；补充类/函数职责、调用顺序、校验分层、ID/artifact 保留、并发/超时计时、取消清理与关键断言说明。配置样例和打包声明也增加中文说明。
- 行为边界：本轮只改注释/文档字符串；作为模型工具描述使用的 @tool docstring 保持原样，在附近补中文说明，未改接口、错误码、测试数据和执行逻辑。
- 验证：对修改前后 15 个 Python 文件做 AST 对比（忽略文档字符串），全部一致；单独检查 @tool 描述也全部一致。现有回归 **35 passed, 26 warnings in 18.48s**，git diff --check 通过。未增加新测试或真实 API 调用。
- 下一步：后续开发同步维护中文注释；仍优先补齐完整联网研究到报告的实际验收。

### 2026-12-12 — 固化面向学习的二开协作与验收方式

- 用户要求：后续二开先解释现有问题、改造要解决什么以及目标效果；开发后补齐中文注释、讲解代码、列出修改位置，执行并详细解释验收，必要时补充其他学习材料。
- 修改：AGENTS.md 新增第 6 节，固化“问题证据→改造价值与标准→实现与注释→调用链与文件讲解→验收→效果与边界→学习补充”的交付顺序；PROJECT_CONTEXT.md 同步记录偏好。
- 本轮只修改协作文档，未改业务代码或执行真实 API；验证采用 git diff --check，不为纯文档偏好变更重复运行功能测试。
- 后续每项开发按该流程交付，同时保留小步推进、真实证据与已授权范围的约束。

### 2026-12-12 — 真实研究基线与 HTTP MCP Manager 首版

- 用户授权：先完成真实研究链路验收，再进入 MCP 二开；不同时实施 Context/Memory 等其他模块。
- 真实基线：最终 41.83 秒，主图及子图节点均执行；6 次 Tavily 调用成功、12 个不同来源，最终引用其中 2 个官方项目来源；597 个汉字，最终 finish_reason=stop。报告与证据见 logs/research-baseline/accepted/；早期空报告、超时与采集不足记录保留，详见 research_baseline.md。
- 基线改进：新增 model_options.py 及 DeepSeek 思考开关；空报告明确失败；增加可选搜索查询/结果数量限制和截断披露；run_baseline.py 独立采集真实工具和模型回调。引用 URL 匹配不代表逐句核查；压缩仍观测到 length。
- MCP 原问题：旧入口仅单 HTTP 服务、固定 root+/mcp、发现失败静默返回空列表；缺少命名隔离与明确诊断。真实测试还发现 SDK 清理异常可能覆盖取消。
- MCP 实现：runtime/mcp 的 config、manager、adapter；多 HTTP endpoint、显式白名单、认证头环境变量引用、稳定工具别名、安全逐服务状态、超时与局部失败隔离。复用 SDK 协议和短连接；隔离 SDK 子任务并等待清理，保留取消语义。
- 接入：Configuration 新增 mcp_servers、发现超时和严格模式，utils.load_mcp_tools 接入 Manager 与 ToolRuntime。旧配置的路径和名称保留兼容，新格式不追加路径。新增子包列入 pyproject。
- 验收：`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` 下执行 `python -m pytest tests/unit tests/integration tests/test_structured_output.py -q --disable-warnings --junitxml=logs/mcp-acceptance.xml`，**72 passed, 26 warnings in 20.72s**，无失败/跳过；包含 6 项真实本地 HTTP 场景，检查 initialize、DELETE、会话表及取消清理。验收器的固定事件测试不冒充真实研究。
- 演示：run_mcp_demo.py 真实本地发现→调用，ok=true，initialize=DELETE=2；证据见 logs/mcp-demo.json。wheel 含 4 个 MCP 模块及 model_options，解包独立导入通过，.env 未入包。相关 Python 编译及 git diff --check 通过。
- 服务已重启，/ok=200，Schema 包含 MCP、模型模式和搜索预算字段。没有擅自配置外部业务 MCP 服务或导入私人数据。
- 学习与边界：新增核心代码含中文注释。每次调用新建短会话，不支持跨调用有状态 session；未实现 stdio/连接池、OAuth 刷新或全局限流。详见 mcp.md 与 research_baseline.md。

### 2026-12-12 — 补齐正式前后指标实验

- 原问题：已有单次功能验收与少量故障对比，不足以证明稳定性能、成本或质量收益；本轮暂停新增业务模块，补受控重复实验和真实研究配对。
- 基准：be9e0f39bf25218b8069dcddb3543ed13c66493f 的旧调度/加载函数，固定当前依赖与共享模型兼容修复。不是原始全仓库历史安装；真实研究只切换工具调度，并有处理组差异回归证明没有只改标签。
- Tool Runtime：7场景每版30次，420条主记录；未知混合健康完成0/90→90/90，非法参数/执行异常分类0/30→30/30，虚构canary暴露30/30→0/30；并发峰值8→2，批次p50约17→62ms是治理代价。正常同容量p50约18/17ms，不宣称提速；父级取消两版均通过。
- 失败保留：10ms超时新版本健康0/90，整体契约新旧均0/30。100次sleep(5ms)实测p50约15.4ms；独立100ms超时补充60条，新版30/30、旧0/30满足目标，不能并入原成功率或宣称唯一根因。
- MCP：80次真实HTTP。健康调用与会话关闭均10/10；旧无诊断0/10、新明确诊断10/10；同名组合路由1/2→2/2。混合故障原仓库N/A，SDK gather仅作单独参考，不虚构旧版原生多服务能力。
- 真实研究：8次全部生成报告；既有≤800字辅助机械验收旧2/4、新4/4，但按任务≤500字和至少2官方来源核对，两版均1/4。两组Python任务官方来源未落实，压缩均有3次length；没有研究质量收益证据。全部运行耗时中位数41.415/40.840秒，观测Token合计187968/184345，usage缺失0，不能推导稳定速度或账单改善。
- 交付：scripts/benchmark_tools.py、benchmark_mcp.py、benchmark_research.py、analyze_research_benchmark.py；docs/benchmark_results.md及两份组件报告。原始文件、hash、配置、顺序、实际报告均保留；脚本拒绝覆盖证据，防覆盖CLI检查通过。
- 验证：统一回归 **73 passed, 27 warnings in 21.94s**，新增实验处理组差异用例；研究设置一致、生产源码hash未变化。业务Runtime/MCP未改，不因观察结果调参或删失败记录。
- 下一步：先对来源约束与压缩证据保留提出最小改造/验收设计；不凭本轮结果宣称整体Agent成功率或质量提升，不直接推进多个新模块。

### 2026-12-12 — 保留核心、精简封装、修复来源约束与压缩截断

- 目标：处理上一轮真实实验发现的来源要求未落实和length笔记被接纳；保留Tool Runtime/MCP容错、诊断、并发及取消清理，删除没有调用价值的封装。
- 精简：validator.py移入executor.py私有函数，删除ToolRegistry.list_tools及生产execute_tool_safely。与工作区快照核对3项AST等价、14个差分输入一致，历史实验仍能提取旧函数。
- 实现：新增source_policy.py、compression.py；修改utils.py、deep_researcher.py、state.py、configuration.py。显式域名双重过滤、artifact/状态来源账本、紧凑压缩/有界重生成、报告引用/长度/截断检查与有限重写；均有中文注释。来源域为空保持不限制，不自动推断官方域。
- 配对实验：冻结改造前19文件及SHA256，不含.env；2主题×2重复×2版共8次真实研究，AB/BA、同起始配置，旧utils和整图独立加载。本轮全部工程检查旧0/4→新4/4、来源约束0/4→4/4、≤500汉字2/4→4/4、接纳压缩完整3/4→4/4；4/4均生成报告。
- 代价：耗时中位数35.63→42.175秒，观测Token合计163800→231640，Tavily8→19调用。小样本、模型/实时检索/缓存未控制，不宣传提速、省钱或语义质量提升。新版6次压缩均首次stop，真实重试恢复尚无样本，有限重试/耗尽由离线注入验证。
- 验证命令：禁用pytest插件后使用项目python执行`-m pytest tests/unit tests/integration tests/test_structured_output.py -q --disable-warnings --junitxml=logs/refinement/regression-final.xml`，实际**137 passed, 37 warnings in 21.43s**。`scripts/benchmark_refinement.py --live --repeats 2 --timeout 180 --output logs/refinement/paired`完成；audit确认源码未变、模型/配置一致、usage无缺失。
- 安装/服务：离线wheel构建及解包独立导入通过，新模块齐全、无validator/.env；已核实并重启本项目旧服务，/ok=200、新图加载。本地图Schema有6个新配置；认证未改，未认证助手API403，未宣称HTTP Schema或浏览器登录验收通过。
- 记录：docs/refinement_results.md、source_policy.md、compression_design.md；logs/refinement/含快照、逐次报告/回调/原始记录、审计、XML、wheel及服务检查。旧logs/experiments失败记录保留。更新README、架构/验收和项目上下文，无推送/重置。
- 学习收获：工具能成功不等于任务合规；来源账本应独立于模型摘要；finish_reason属于交付协议；预算上限与实际Token不同；工程约束提高可能付出更多检索/模型调用，必须一起量化。
- 下一步：抽查事实与引用支持关系、固定资料回归，再按真实缺口决定Context或业务MCP开发。

### 2026-12-13 — 固定资料事实/引用与输入Token基线

- 用户授权继续下一步开发实验；本轮实现实验基础设施，未改生产工作流。新增固定8事实/2官方页面夹具，3个实验/分析/行为探针脚本及2组测试；README和项目记录同步。
- 真实实验：普通3条工具正文与重复12条正文对照，事实/来源/任务相同，各2次AB/BA。真实Researcher仅探测一次决策、固定历史压缩与报告，报告重写计入；共14次DeepSeek请求，无搜索和Supervisor，usage缺失0。
- 测量：Researcher输入1519→3202、压缩816→2499Token；两组总输入9843→15694、总输出2708→1619。重复笔记2/2为DSML协议且八项事实0/8，不能把短输出/更快当优化。工程检查4/4仍通过，暴露校验缺口。
- 逐项复核：普通两份笔记均保留8/8，报告8/8、8/8；重复报告5/8、6/8。由本次助手按预设标准核对，非盲、无独立人工评审，不是通用语义质量分。旧两报告定点抽查发现取消对象/时机错误及无依据版本补充，不据此给旧全体报告评分。
- 原账目复核：摘要模型15→35调用、单次平均输入约1921→1930，不能把总Token增长直接归于重复历史。旧日志没有保存所有笔记，不倒推其均出现DSML。
- 验收：统一pytest实际151 passed, 37 warnings in 21.14s，日志logs/context-baseline/regression.xml；事件门控制的9项实际Python3.11取消行为均通过。实验前后生产源码SHA256一致，代码新增含中文说明，无新生产依赖/服务重启/远程推送。
- 最终核对：final_audit.json八项全部通过，14次真实请求均观察到完整usage；补充兼容标记和编写者说明后的新增14项复跑通过。该次耗时367.69秒，诊断在Python依赖文件读取处观察到停顿，之后正常完成；不将此耗时当作业务性能或确定平台根因。
- 失败保留：两份DSML笔记原样保存；复核hash初稿CRLF/LF不一致被分析器拒绝，另存review-text.json；当前夹具provenance纠正为助手整理，仅编写者说明变化，原运行副本/hash和纠正记录保留。
- 说明与证据：docs/context_baseline.md、logs/context-baseline/。下一步限定压缩边界只读上下文与协议拒绝，去重/格式分别验证；完整Context/Memory尚未实现。

### 2026-12-13 — 压缩入口上下文整理首版与五组对照

- 用户授权完成上轮事项后进入下一步。新增compression_context.py，修改compression.py、deep_researcher.py、state.py；保留Runtime/MCP和原主流程。只读资料分类、请求参数保留、精确去重、协议拒绝/同预算纠正；原历史、raw_notes和独立来源不丢。多模态回退保持原消息，不承诺文本投影。
- 首轮原型14次发现参数保留应补齐，代码复核后重新冻结并完整重做最终14次；paired与final目录分别保留。原型30次模型请求/66611Token，最终29次/65555，两阶段59次/132166，不合并质量指标。原型源码按原SHA256恢复并核实，最终源码与测量hash一致。
- 最终重复场景：legacy严格门槛1/2、笔记8/8与0/8；新版2/2、两份笔记8/8；压缩输入2499→1011（约-59.5%），两次总Token9560→8700，但旧版质量不同，不称同质量节省。guard_only一次真实协议拒绝后恢复；原型一次耗尽明确失败也保留。
- 消融：共享新输出检查，raw/去重/投影/组合初次输入为2499/816/2898/1011；去重组更省、同样八项保留，投影未证明额外语义收益。短历史新旧均2/2保留八项，但输入816→1011、总Token6563→9093。投影是数据边界/参数和错误分类的工程取舍，不宣传全场景成本优势。
- 助手按预设八项逐项核对14份产物，新版四份报告/笔记均覆盖八项，无独立人工评审，不做通用质量评分。复核中文曾在PowerShell管道损坏，已另存UTF-8 review-readable.json，评分/hash/产物不变；上一轮复核也提供可读版本。
- 验收命令：项目python运行`-m pytest tests/unit tests/integration tests/test_structured_output.py -q --disable-warnings --junitxml=logs/context-refinement/regression-final.xml`，最终**172 passed, 37 warnings in 20.98s**。首轮有1项旧MCP HTTP发现超时，其余171通过；同参数MCP5项单独通过，完整复跑通过，未改MCP源码/参数或宣称根因已定。新增21项测试，公开最小旧源夹具不依赖私有日志；中文说明修正后4项节点测试另通过。
- 安装/启动：wheel含新模块，四个改动源码逐字节匹配实测版，无.env/旧validator；解包独立导入通过。本地2024旧服务身份核实且空闲后重启，/ok=200、主图导入成功，认证未改，无认证助手API403，未重新验收Studio登录。
- 证据/说明：docs/compression_context.md、logs/context-refinement/final、paired、review-readable.json、analysis-readable.json、所有失败与通过XML、wheel/server/final-audit。git diff --check和编译通过，无推送/重置。
- 下一步：真实研究轨迹、短历史策略选择和输入预算；完整Context/Memory及业务MCP认证仍未实现。

### 2026-12-13 — 上下文归位与 utils 职责拆分

- 原问题：上下文实现平铺顶层，与最初runtime/context设计不一致；utils.py混合搜索、工具组装、MCP加载/认证、模型辅助和消息处理。用户授权按学习需要拆分，并指出多轮二开未及时Git提交。
- 目录归位：上下文唯一实现迁至runtime/context/manager.py、strategies.py，统一包入口；顶层两个旧文件只保留对象别名。pyproject显式增加子包，工作流/当前脚本改规范导入；历史快照不改。新增新旧异常/别名及真实旧结果pickle兼容测试2项。
- 职责拆分：utils.py原968行→88行兼容入口，27个函数/常量移入runtime/tools/search.py、catalog.py、runtime/mcp/loader.py、auth.py、model_utils.py、message_utils.py。函数体/装饰器/工具描述不改，模块补中文职责说明；deep_researcher继续保留节点主线，仅改导入。搜索/MCP测试patch实际实现模块，历史MCP基线包装器AST定位改auth.py。
- 静态证据：scripts/verify_utils_layout.py实际通过，27个函数/常量完整AST相同、工作流仅职责导入变化、其余生产文件逐字节相同、两个工具模型可见Schema/描述相同。前一目录阶段收尾发现configuration.py仅补末尾换行，严格字节检查失败已保留并更正“完全不变”说法；修正检查列出该差异，不掩盖原记录。
- 实际回归：目录阶段174 passed、37 warnings；拆分完成旧174项通过；补3项导入/工具组装/历史基线验收后，统一命令`python -m pytest tests/unit tests/integration tests/test_structured_output.py -q --disable-warnings --junitxml=logs/utils-layout/regression-final.xml`得到**177 passed, 37 warnings in 28.37s**，无失败/跳过。警告为现有依赖弃用，未为过测试放宽断言。
- 安装/启动：离线wheel构建通过，29个项目源码文件与wheel匹配，29个模块独立从解包目录加载、主图导入和旧入口身份通过，工具契约相同；wheel无.env。核实本项目旧进程后重启localhost:2024，/ok=200、未认证助手API403；未重新验收Studio登录、远端OAuth或付费研究。
- Git核查：本轮开始HEAD仍be9e0f3，前几轮成果大量untracked，git diff --stat不包含它们；.env未跟踪且被忽略，候选文件未命中本机实际秘密值。宽泛sk规则误报历史URL子串，原结果保留，修正规则后无命中。建议一次如实累计阶段提交，不补造各模块历史版本，不推送。是否提交及hash须以任务结束实际Git日志为准。
- 文档：docs/code_structure.md说明问题、目录、调用链与验收；docs/git_checkpoint.md说明模块完成边界与保存办法；README、architecture、context_layout及本文件/上下文同步。证据在logs/context-layout、logs/utils-layout，日志仍被忽略，代码commit不会自动备份原始实验。
- 效果与限制：改善代码归属、依赖定位与学习入口，没有测量运行提速/维护工时，不新增Token收益宣称。完整输入预算、Memory、Observability及外部业务MCP仍是后续任务。下一步先保存可验收状态，再评估真实轨迹/短历史策略与输入预算，不同时扩展多个模块。

### 2026-12-13 — 提交前暂存区行尾空白修正

- 用户运行git diff --cached --check发现行尾空白。此前git diff --check只检查已跟踪的工作区差异，没有覆盖当时untracked的新文件，原“检查通过”不能等同于完整暂存区检查通过；本轮纠正该验收缺口。
- 实际清理2份项目记录和6份搬移后的辅助实现，仅删除行尾空格/制表符；先确认暂存内容与工作区一致再修改，保留清理前本机副本，不混入用户其他修改。
- 验证只规范文档字符串行尾空白后比较业务AST，其他字符串/参数不忽略；两个模型可见工具描述及Schema仍逐字相同。scripts/verify_utils_layout.py及历史MCP包装器比较明确允许这一格式差异。
- 历史源码夹具按原字节和SHA256保留；.gitattributes仅对该单个归档源码关闭blank-at-eol检查，其余代码继续默认规则，不改历史实验/快照或伪造hash。
- 验证证据：logs/whitespace/before-check.txt、before/、layout-check.json、regression.xml；静态核对通过，完整回归结果见该XML与任务回报。将对应修正重新暂存后运行git diff --cached --check，避免只清理工作区而提交旧版本。没有执行commit或push。

### YYYY-MM-DD — 任务名称

- 目标：
- 涉及文件和关键源码位置：
- 原有行为 / 待解决问题：
- 实际修改和设计取舍：
- 验证命令与真实结果：
- 风险、限制和未完成项：
- 下一步：
- 可用于面试解释的收获：

## 6. 学习方法与验收习惯

- 每天以 3–4 小时为常规预算，围绕可验收的最小工程任务推进。
- 源码讲解优先解释调用关系、状态流转、工具执行路径及设计动机。修改后自己阅读关键 diff，能复述每个模块为何存在及如何接入。
- 暂不要求把历史章节内容逐字迁移；遇到不理解的具体源码时，在当前实际代码中补做有针对性的学习。
- 对实验结果保存具体用例、配置、代码版本与输出；真实数据出现后再提炼简历表达。
- 若任务结束时发现文档过时，应在当前工作范围内同步更新，便于下一次新对话接续。
