# 源码学习与二次开发进度

更新时间：2026-12-14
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

## 2. 当前阶段：核心二开与限定场景真实闭环完成，材料已整理

最新收尾：6646f94维护/图文阶段提交已推送。真实DeepSeek、官方资料HTTP MCP、主图、Runtime、Context、SQLite和追踪双任务功能闭环通过，记忆0→1并进入真实监督器，MCP10开10关；17次模型请求、45025观测Token。修复MCP文本块来源遗漏，新增7项回归/脚本保护，日常225项通过、2项historical另行通过。任务B仍有未充分回答的子问题，不宣称事实准确率或语义完整率。详见final_acceptance.md；核心版阶段收口，最终Git状态以实际记录为准。

此前固定模型串联演示与中文材料整理已完成：两任务返回、记忆0→1、MCP10开10关，无外部费用；当时公开209项、本机完整211项通过。该历史演示不与后续真实模型验收混为同一实验。研究改善仍限于受测来源/交付和固定资料保留，不宣传全主题事实正确率/性价比提升。

### 2.1 基线核查清单

- [x] 已核对Git分支及工作区；2367e13为此前已推送基线，本次用户授权将可观测性与整体材料统一归档/同步，实际状态以Git核对为准。
- [x] 已核对README、LICENSE、依赖、环境样例、入口及包根。
- [x] 已确认项目虚拟环境、启动方式及pytest命令。
- [x] 已整理主图/子图、工具、压缩、来源状态与报告调用链，见architecture.md、refinement_results.md。
- [x] 已核对BaseTool、旧MCP和状态/裁剪入口；未将新来源状态称为长期记忆实现。
- [x] 已执行真实研究基线及两轮配对实验，命令、失败、报告和用量均记录。
- [x] 最新离线/本地HTTP完整回归211项通过；原完整研究、固定资料基线及五组压缩对照分别留档，不混为一个成功率。
- [x] 确认并完成 researcher_tools 工具执行边界的 Tool Runtime 接入；保留 Supervisor 调度。
- [x] 更新本文件及必要的项目上下文，不对尚未实际完成的任务打勾。

### 2.2 当前核查结果（历史明细另见任务记录）

| 记录项 | 当前内容 |
| --- | --- |
| 核查日期 | 2026-12-14 |
| 分支 / commit | main；2367e13为本次归档前基线，当前归档范围为可观测性、五模块演示、README及项目材料；最新提交与远程状态以Git为准 |
| 实际上游及许可证 | README为LangChain Open Deep Research，LICENSE为MIT、Copyright (c) 2025 LangChain |
| Python 与依赖管理 | pyproject要求>=3.10；实际项目虚拟环境Python3.11.7，使用DeepResearch-Agent-Runtime/Scripts/python.exe |
| 实际包根目录 | `src/open_deep_research/`；新增 `runtime/` 与 `runtime/tools/`，wheel 打包检查通过 |
| 研究入口 | `langgraph.json` 中的 `deep_researcher.py:deep_researcher` |
| 主要 Supervisor / Researcher 或实际等价节点 | 主图澄清/简述→Supervisor子图→Researcher子图→压缩→报告，均在deep_researcher.py |
| 工具调用入口与结果结构 | `researcher_tools` → ToolRuntime → BaseTool；ToolResult 转回 ToolMessage，保留调用 ID、内容与 artifact |
| 原有上下文 / 记忆能力 | LangGraph状态与reducers；服务使用in-memory runtime/persistence。Memory核心版SQLite已实现；checkpointer与MCP令牌store保留原职责，未做全面验收 |
| 原有 MCP / 日志 / 测试能力 | 旧单HTTP加载入口保留兼容；新增Manager/Runtime测试与回调实验证据，详见mcp.md、benchmark_results.md |
| 最小运行命令及结果 | langgraph dev --host 127.0.0.1 --port 2024 --no-browser --no-reload；已重启、/ok=200。认证保留，未认证助手API为403 |
| 测试命令及结果 | 禁用pytest自动插件后执行tests/unit、tests/integration、tests/test_structured_output.py，最新211 passed；结构整理验证27个函数/常量AST相同、工具契约相同；此前最终14次条件运行和29次真实模型请求单独留档 |
| 外部依赖和本地阻塞 | 本轮DeepSeek/Tavily联网成功；受保护的HTTP Schema未重新验收登录，已独立检查本地图Schema |
| Tool Runtime 改造切入点 | researcher_tools→ToolRuntime.execute_many；未使用的execute_tool_safely已删除，历史Git/快照实验保留 |

## 3. 五个模块的进度

每个模块独立记账，只有代码、接入和相关验证真实完成才更新对应状态。

| 模块 | 当前状态 | 下一件事 |
| --- | --- | --- |
| Tool Runtime | 首版已实现，离线及真实研究用例均已执行 | 按业务场景扩展适配，保持取消与错误边界 |
| MCP Manager | HTTP 首版实现，真实本地协议及原加载入口验收通过 | 明确业务 MCP 服务后验收外部认证与权限，不宣称 OAuth 已完成 |
| Context Manager | 压缩只读证据/去重/协议检查、紧凑格式及可选估算输入预算首版已接入 | 按用户最新学习目标阶段收口；精确计数/分块/全节点预算未实现，仅遇实际需求再评估 |
| Memory Manager | 核心版完成：SQLite、用户隔离、简单主题检索、真实工作流读写接入 | 阶段收口，向量检索/过期/事实纠错按实际需求再扩展 |
| Reliability & Observability | 核心版完成：安全JSONL、运行/节点/模型/工具关联及结果汇总，取消/故障验证 | 阶段收口，不搭监控平台；需要时再补日志保留或告警 |
| 整体演示与简历材料 | 已整理并执行：串联演示、整体评价、中文README、面试材料及历史样例 | 用户自行复述/复现，审阅后保存阶段成果；新功能仅按实际需求 |

每项模块完成标准见 `PROJECT_CONTEXT.md`。如果基线显示原代码已经提供某项能力，则把该模块调整为补齐真实不足，并记录具体证据。

## 4. 下一条开发任务（可直接发送给 Codex）

> 先读AGENTS.md、project_review.md和demo_guide.md。核心开发和整体演示材料已完成；可观测性与演示/材料已获用户授权归档并同步仓库。下一步优先用户自行运行演示、理解调用链与实验边界，再保存阶段成果和整理投递材料。不要为了填满模块继续扩展框架；独立中文前端仍未实施，需用户另行明确。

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

### 2026-12-13 — 压缩入口输入预算及紧凑格式首版

- 用户授权下一步开发；本轮前工作区干净、HEAD b4df4d9，基线Git archive和旧节点/准备器/策略快照留档，不切分支或改旧证据。
- 原问题：短历史固定包装开销；大量独有资料无法靠去重缩短；旧压缩仅约束输出，没有调用前输入检查。
- 实现：token_counter.py提供明确标注utf8_bytes_v1的离线估算，manager增加相同records的compact包装，strategies逐次检查含系统/重试指令的完整输入；新增预算异常继承原明确失败，穿过Supervisor兜底。Configuration/节点接入并记录整数估算元数据，输出预算仍独立。默认readable/None保留旧行为，仅.env.example新增启用示例，本地.env未改。
- 正常/失败验收：相同records/原始历史/请求参数/来源保留、边界相等与超1、系统指令计入、重试新增提示超限、非文本拒绝、参数验证、真实节点和Supervisor失败传播。原177项，新增15项后最终192 passed, 37 warnings in 22.28s；首次完整191通过，补Supervisor测试后192通过，XML均保留。
- 离线前后：Git b4df4d9独立旧实现vs新节点，5场景10次；短/重复完整请求估算4165→3986约-4.3%，八事实/两来源保留；独有长资料、超长任务、非文本从各1次调用→0，拒绝不冒充任务完成，原状态均不变。
- 真实固定压缩AB/BA两对4次成功，均首次stop，无搜索/报告：输入每次1011→948约-6.2%，输出905/802/647/713，共6985Token、usage缺失0。助手按K1–K8核对四份笔记均覆盖八项并绑定hash，无独立评审。输出长度/缓存不同，不能归因总成本或耗时收益；948仍高于早期仅去重816，短历史开销没有完全消除。
- 联网失败保留：live-paired四次均连接失败、usage缺失；联网重跑live-network四次成功，两阶段分开。SDK可能内部重试，回调数不是精确HTTP请求数；无usage不补零或推算失败费用。源码hash在真实成功测量前后及最终核对一致。
- 包与启动：wheel新增计数模块、源码匹配、无.env，独立导入/图加载通过。核实旧项目进程后重启localhost:2024，/ok=200、未认证助手API403，认证未改；无浏览器登录或完整研究重跑。
- 证据：docs/input_budget.md；logs/input-budget含baseline.zip、paired-final、live-paired、live-network、live-review.json、regression-final.xml、wheel-check/server-check。未提交/推送；原日志与夹具不改。
- 限制/下一步：UTF8为保守代理、非精确tokenizer，输入上限非模型总窗口，尚无输出预留统一预算；不裁剪/相关性选择/分块，过大就拒绝。原轨迹正文未完整存档，未声称做完真实长轨迹阈值标定；先补脱敏轨迹和误差/拒绝率，再决定后续策略。

### 2026-12-13 — 明确学习项目的适度开发边界

- 用户明确：重视学习、整体功能改善与有实质的二开，不需要复杂通用框架或每个细节都超越基线。
- 调整：Context阶段先收口；五方向作为候选，不逐项穷尽实现。后续按代表场景的主要目标及关键正常/失败路径验收，不追求所有指标同时变好，不重复付费证明小幅包装收益；性能宣称仍需证据，既有测试/失败不删。
- 实际修改仅AGENTS.md、PROJECT_CONTEXT.md及本文件，保留上一轮全部工作区改动，没有改业务代码、执行付费调用、提交或推送。验证采用文档差异与git diff --check，不重复运行功能测试。
- 后续建议：从可演示的完整研究场景发现最有价值缺口，再做最小增强；中文注释和调用链讲解继续保留。

### 2026-12-13 — Memory Manager核心版与主图对照

- 用户授权开发Memory；先检查已有LangGraph状态、Store、MCP令牌读写和认证。研究代码此前未持久化/检索研究记忆；不宣称框架本身没有这些能力。基线冻结实际工作区31份源码/配置（含上轮未提交Context），原192项回归通过，不能只用HEAD b4df4d9代表基线。
- 核心实现：runtime/memory/models.py、store.py、manager.py及包入口；标准库SQLite、按用户SQL限定、显式连接关闭/事务回滚、报告节选上限2000字符、主题上限1000字符、内容ID幂等；关键词/中文二字片段检索同用户最近100条，最多2条，无额外LLM/向量库。
- 接入：write_research_brief先据当前输入生成简述，再给Supervisor历史参考；final_report_generation通过原节点校验后保存。state新增ID/读写状态码，config新增memory_enabled，pyproject显式声明包，默认库目录Git忽略。.env.example提供启用/路径/本地身份示例，本地.env不改。历史URL不进入本次source_urls；记忆可能过时或有误，节点校验不等于事实核实。
- 身份：使用已安装API注入的langgraph_auth_user_id保留字段，忽略metadata.owner/客户端user_id；仅本地脚本可显式环境回退，路径仅服务端环境设置。身份缺失不访问DB；存储故障返回unavailable并保留原研究，失败/被拒绝报告不保存。原认证/checkpoint/MCP Store不改。
- 实验：scripts/run_memory_demo.py，真实编译主图+SQLite、固定模型，开关两组各A/B/跨用户C/无关D共8次图运行；相关参考0→1且实际进入Supervisor，跨用户/无关主题0，重开存储可读，本次来源账本不混入历史URL。单元另启动独立Python进程读取，未把对象重建冒充进程重启。
- 验收：初批11项通过，新增主图测试后本轮12项；完整回归204 passed, 37 warnings in 26.06s，无失败/跳过。wheel含memory子包、源码匹配、无.env/数据库，隔离导入/图加载/SQLite往返通过。旧本地进程身份核实后重启，新监听者属于新launcher，/ok=200，未认证助手API403；未重做浏览器登录或认证HTTP记忆读写验收。
- 效果/限制：证明跨任务记忆复用、持久化与核心隔离，未证明真实报告质量、Token/耗时/搜索次数改善；检索仅词面匹配、100条候选，不做向量/过期/事实纠错。本轮无外部模型或搜索调用。线程取消后存储操作可能完成，不提供分布式事务。
- 说明：docs/memory.md，README/architecture/项目记录同步；logs/memory-core含基线、comparison.json、XML、wheel/server及最终审计。保留上轮未提交改动、旧实验和夹具，无commit/push。按用户标准核心目标完成即收口；下一步先保存成果，再评估最小可观测性或整体演示。

### 2026-12-14 — 上下文与记忆阶段成果提交/远程同步

- 用户明确授权推送到个人仓库origin/main。本次归档范围包含上轮上下文输入预算、紧凑格式和本轮Memory核心版，以及对应测试、演示、配置样例与文档。
- 提交前核对当前生产源码与204项回归实测版本SHA256一致，不因仅文档记录变化重复执行整套功能实验；扫描Git候选文件未命中本机.env秘密值或密钥形态，.env未跟踪，默认记忆数据库被忽略。
- 保留本地密钥、虚拟环境、记忆数据库、日志及原实验；不强制推送、不重置历史。远程同步的实际结果以Git输出和refs/heads/main对照为准，不把操作说明或授权当成已推送证据。

### 2026-12-14 — 轻量可靠性与可观测性核心版

- 用户授权进入第五模块；先核对SDK回调、现有ToolResult耗时/错误码和实验回调。已有框架run_id及LangSmith不重复实现；新能力为本地安全关联/汇总和SDK可能未抛出的Runtime错误补记。基线2367e13、工作区干净，Git archive留档。
- 实现：runtime/observability/tracer.py和metrics.py及包入口；根UUID独立JSONL、span父子关系、节点/模型/工具状态和耗时、数值usage/缺失标志。只记录固定节点名/内置工具名、动态工具指纹、UUID/计数；不写提示词、参数、正文、异常原文、用户/线程身份。Runtime在有handler时补最终结果和取消，无handler走旧入口；主图可选挂接后仍为CompiledStateGraph。
- 配置：RESEARCH_TRACE_ENABLED/RESEARCH_TRACE_DIR仅进程环境控制，默认关闭、本地.env未改，默认日志目录Git忽略。写入故障只累计dropped_events不破坏业务；根结束清理活跃关联。没有数据库、后台任务或远程平台。
- 核心对照：scripts/run_trace_demo.py，真实Researcher子图/工具和本地固定模型，开关前后笔记相同；0→1份关联日志，5次节点、3次模型、3次Runtime调用，定位researcher_tools的1次unknown_tool。运行正常返回仍可有可恢复工具失败；usage缺失明确None，不当真实Token/费用，未宣称加速或质量提升。
- 新增7项测试覆盖正常关联、敏感标记不落盘、框架模型usage、未知工具补记、失败/取消、超时、并发隔离、缺失usage、I/O降级/已有回调、自动开关和项目子图。首次全量210 passed/1 failed，为旧MCP工具发现超时（创建Runtime之前）；SDK关闭流异常随XML保留。MCP代码/参数/断言不改，原参数单独5 passed；最终211 passed, 37 warnings in 24.41s。根因未定，不把复跑成功说成修复。
- 安装/启动：初版和最终wheel分别留档；最终源码匹配，34个项目模块独立从解包目录加载，开启追踪后图类型、自动handler和JSONL汇总通过，无.env/数据库/trace文件。核实本项目旧进程后重启localhost:2024，健康200、未认证助手API403，新监听者归属新launcher；没有浏览器登录或真实研究重跑。
- 文档/证据：docs/observability.md，README/架构/记录同步；logs/observability-core含基线zip、comparison-final、所有失败/通过XML、wheel-final和server/final-audit。未提交或推送本轮，旧实验/夹具不改，本轮无外部API调用。
- 边界：status是调用状态而非报告质量；节点耗时不可相加当总耗时；SDK/Runtime为不同层级不可合计调用数。没有日志轮转、跨进程聚合、费用估算或告警，动态工具用指纹识别。核心目标已达到，五模块核心阶段收口，后续优先演示/讲解与材料。

### 2026-12-14 — 整体演示、研究质量评价与中文README重写

- 用户要求整体演示、对比原项目、分析研究质量并整理材料。本轮不改生产流程/认证/.env，不新跑付费模型；保留已有可观测性未提交改动。
- 新增scripts/run_project_demo.py：真实编译主图、本地HTTP MCP、Runtime、只读上下文/预算、SQLite记忆和追踪，只有模型回复固定。两次独立任务报告返回，记忆0→1，MCP initialize/DELETE各10、无session残留，两份根日志，全部检查通过；这是工程协同，非真实研究质量测试。
- 评价复核原真实实验：单改Runtime严格要求两组1/4；来源修复阶段每版4次，来源0/4→4/4、≤500汉字2/4→4/4、接纳压缩完整3/4→4/4；耗时35.630→42.175秒，观测Token163800→231640。固定重复压缩2499→1011，旧笔记八项覆盖8/8和0/8、新组两次8/8；旧报告8/8和5/8、新组两次8/8，助手复核非独立。紧凑包装1011→948仍高于仅去重816。不同基线不拼总体提升率。
- README中文重写：项目定位、上游/本人边界、实验及代价、安装/DeepSeek显式配置、认证提示、免费演示/付费研究区别、可选开关、结构和测试。原初始README归档docs/upstream_readme.md，LICENSE不改、不把上游排名当本项目成绩。
- 新增docs/project_review.md、demo_guide.md、project_pitch.md；docs/evidence含4份未改写历史样例、SHA256和最小指标/usage摘录，不公开.env、数据库或完整请求回调。样例为历史生成产物，非知识权威。原始证据仍在本机日志，不宣称分享包包含完整原始实验。
- 验证：整体演示通过；README的新克隆公开子集命令实际209 passed, 27 warnings in 25.74s（排除依赖私有旧快照的2项）。此前本机完整211不因此改成209，也不误称新克隆可直接重跑所有历史。新增材料本地链接及样例hash通过，生产源码与上一轮实测SHA256一致；不重复付费/整套业务实验。
- Git：无本轮commit/push，保留原代码/失败/旧实验；最终检查覆盖tracked及untracked空白、链接和本机秘密值。下一步优先用户复述演示和材料，再保存阶段成果，不自动开新模块。

### 2026-12-14 — 可观测性与整体项目材料阶段提交/推送

- 用户明确授权本轮提交并推送origin/main，归档可观测性代码/测试、整体演示、中文README、研究评价/演示/面试材料与可分享历史样例，保留原历史。
- 提交前重新核对生产源码SHA256与完整211项实测版一致，公开209项及串联演示证据有效；扫描Git候选文件未命中本机.env秘密值或密钥形态。仅记录核查，不重复付费研究或机械重跑已通过的全套实验。
- 暂存/提交排除.env、虚拟环境、SQLite、原始logs及运行追踪；不force-push、不改认证、不重置分支。提交hash和远程是否同步以Git输出及refs核对为准，不把授权当成功推送证据。
- 分享样例在暂存前统一标明UTF-8/LF规范文本哈希，并另存历史原始字节哈希，避免跨平台Git换行转换造成误判；样例正文不改。

### 2026-12-14 — 代码职责与冗余审查（未实施重构）

- 结论：保留五模块核心结构，优先小范围统一失败语义与整理依赖，不因文件较长继续拆分主图。
- 离线探针实际复现：researcher_subgraph抛出普通RuntimeError后，supervisor_tools因宽泛兜底返回END；报告模型抛出RuntimeError后，final_report_generation将错误文字作为final_report返回。两者均未向调用方抛错，不能仅凭图正常结束判断研究成功；压缩不完整异常已有专门传播分支。
- 静态核对：DeepSeek两种标识在旧MODEL_TOKEN_LIMITS中均查不到；这影响报告超限后的旧回退路径，不代表正常请求失败。依赖中的Exa/Linkup/Azure等服务在legacy中仍有使用，适合评估移入可选依赖，不应直接卸载或删除。
- utils/compression/compression_context是同一对象的兼容导出；历史MCP基线、旧调用方和pickle测试仍依赖它们。两个refinement历史测试依赖未入库快照，公共回归与历史实验宜分开组织；保留历史证据。
- 本轮验证：禁用pytest插件自动加载，执行两个兼容测试文件及source_compression_workflow、memory_workflow、observability三个集成测试文件，28 passed, 26 warnings in 2.37s；探针无外部API调用。不将该结果当作全量回归或研究质量实验。
- 实际修改仅为本条进度记录；生产代码、依赖和目录均未调整。下一步如实施整理，先修失败传播/结果语义并补故障验收，再评估可选依赖；不新增框架。

### 2026-12-14 — 失败处理统一与默认依赖精简

- 用户授权进入审查后的下一轮，限定维护收口，不扩展五模块或另拆主图。保留任务前LEARNING_PROGRESS修改及期间检测到的用户README前三处文字编辑。
- deep_researcher.py新增安全ResearchExecutionError，取消Supervisor的or True静默结束，构造输入后才创建并行任务，异常/取消均等待兄弟任务清理；压缩异常保持原类型。报告仅对不合规输出有限修正，请求失败/空白正文/超限明确抛错，删除静态模型表与字符截断回退，不把错误写成报告或记忆；可选存储失败仍降级。
- pyproject.toml默认直接依赖35→17，原35项在基础或extras全部保留；分离legacy/providers/notebooks/dev。新增historical标记与默认公开回归入口，两个私有快照实验保留显式运行。README同步安装/失败行为/测试说明，中文注释和调用链写入code_structure.md第5节。
- 同输入Git旧版864454c/新版离线对照3例：旧版均正常返回，报告错误包含合成异常原文；新版均抛安全阶段/错误码，无原文。新增9项测试覆盖失败、取消、参数缺失、报告异常/空/空白/超限、真实主图阻断写作/记忆及根追踪失败。
- 实测：日常pytest 218 passed, 2 deselected, 27 warnings in 26.24s；9项故障+2项历史显式合跑11 passed。五模块演示两任务正常返回、记忆0→1、MCP10开10关。wheel构建、元数据核对、屏蔽15类可选SDK后37模块导入和本地Runtime执行通过；当前环境pip离线dry-run解析通过，无安装/卸载动作。
- 证据在logs/workflow-cleanup/：comparison.json、regression-final.xml、failure-and-history.xml、demo/、wheel-check.json、dependency-check.json；本轮未调用付费模型。未验收全新环境安装、外部认证或浏览器错误展示，不宣称提速/省空间/语义质量提升；构建沿用许可证TOML弃用警告。下一步优先实际复述/演示，再按用户需求维护；未擅自提交推送。

### 2026-12-14 — 整体质量判断与文档配图

- 用户要求评价整体二开质量/准确率，并自行决定README及其他材料配图。结论按维度说明：工程可靠性、受测约束交付与固定资料保留有证据；通用事实准确率、逐句引用支持率及最终五模块统一语义质量尚未评估。真实研究成本增加，不宣称整体更快更便宜。
- README增加流程图和实测图；project_review增加八维判断表、关键失败前后图及最新维护验收范围；demo_guide复用配图，project_pitch同步最近218项日常回归及2项历史实验的范围，保留先前README用户编辑与所有未提交工作。
- 新增scripts/render_project_figures.py（中文注释），从既有docs/evidence/summary.json计算图上数量和成本指数，生成docs/assets三个SVG。流程图以真实Supervisor/Researcher循环及五模块接入点为准；SVG嵌入字形，字体缓存和PNG预览放logs。matplotlib隔离安装到logs/project-figures/deps，默认17项运行依赖不变。
- 实际文档验收通过：3份SVG和PNG预览人工检查，修正流程说明压线并补工具结果返回箭头；图表数字与公开摘要一致，44个本地链接/锚点有效，SVG自包含，同环境重复生成3份逐字节一致。旧研究样例/摘要及上一轮生产/测试源码哈希未变，默认运行依赖仍17项；审计记录logs/project-figures/audit.json。没有重跑业务回归，不把上一轮218项说成本轮重新运行。
- 本轮无LLM/搜索API调用、无新增准确率实验；只将既有证据可视化，不制作未实现的产品界面，不将源码/测试数量当质量分。原始验证记录在logs/project-figures/，未提交或推送Git。

### 2026-12-14 — 阶段归档与最终真实业务验收

- 用户授权先将现有维护收口、依赖整理和图文材料提交到仓库，再完成最终收尾。当前在main保留用户编辑，提交范围排除.env、数据库、原始日志、绘图依赖和运行缓存；不重置历史、不强推。
- 提交前核对上一维护轮生产/测试源码哈希、218项回归证据和三份图的审计；现有成果先建立独立Git检查点，提交hash与远程同步状态以Git实际输出为准。
- 暂存检查发现前一轮未覆盖到未跟踪SVG的行尾空格；本轮在生成器出口统一清理并重新生成，保留原始审计，另核对SVG路径坐标未变及暂存空白检查，不修改历史实验数值。
- Git实际结果：6646f94（17文件）已提交并推送origin/main，连同此前未推送的864454c一并同步。首次推送身份选择失败，后复用本机既有凭据非交互成功；未输出令牌、未改全局凭据设置。
- 实际发现衔接缺陷：真实HTTP MCP成功返回list[text block]，旧来源账本0条（会话2开2关）。source_policy仅展开文字块并沿用既有SOURCE协议，保留AI/错误工具/非文本块拒绝及artifact空清单优先。新增3项来源单测+1项真实HTTP测试，相关55项通过。
- 新增scripts/run_live_acceptance.py：模型和资料均真实，不替换模型回复；白名单资料工具读取两个Python3.11页面节选，复用本地HTTP生命周期。仅验收进程启用记忆、独立库、压缩代理预算和追踪，关闭额外远端追踪；20次模型启动上限、每任务240秒，不改.env。新增3项节选范围/缺失拒绝/请求上限保护测试。
- 真实运行logs/final-acceptance/live-1/一次完成：两报告通过来源/500汉字/压缩/记忆/追踪等功能检查，汉字292/273，记忆0→1并实证进入监督器，初始来源为空、本轮重新取得两页并引用；MCP10开10关、活动0；模型17次开始/完成、无错误，提供方输入37594/输出7431/合计45025 Token。耗时96.128/19.804秒，不归因于记忆提速。只读输入代理估算10019/15260（上限60000），不是实际Token。
- 最终日常回归225 passed, 2 deselected, 27 warnings in 60.48s；历史2 passed, 36 warnings in 3.15s。原始对照、回归XML、数据库/追踪均保留在logs，不将本机私有材料混入Git。
- 内容复核：任务B比较了两类取消情形，但具体等待仍运行任务的操作未充分回答；保留原输出，不宣称语义子问题100%完成、通用准确率提升或省钱。未调用Tavily/网页摘要，不验收Studio登录和外部OAuth。
- 交付docs/final_acceptance.md、两份原样报告与最小JSON摘要，并同步README/整体评价/演示/面试/上下文和AGENTS状态。核心开发与限定场景功能验收阶段收口，下一步以用户复述/演示为主；最终收尾另行Git归档并同步，结果以Git记录为准。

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
