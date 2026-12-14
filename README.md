# DeepResearch-Agent-Runtime

基于 [LangChain Open Deep Research](https://github.com/langchain-ai/open_deep_research) 的二次开发项目。保留 Supervisor / Researcher 多 Agent 研究流程，围绕工具、MCP、上下文、记忆和可观测性补齐核心工程能力。新增代码包含中文注释。

**定位：可运行、可解释、可演示的核心版本，不是生产级通用 Agent 平台。**本仓库贡献与效果边界如下。

![研究主流程与五个二开模块](docs/assets/runtime-overview.svg)

图中保留Supervisor/Researcher研究循环，标出工具执行、证据压缩、历史参考和本地追踪的接入点；绿色也包含原有出口的增强，不代表所有节点从零实现。

## 功能与二开边界

根据问题澄清需求、拆分子任务、检索资料、压缩笔记并生成带来源的报告。支持 DeepSeek 等模型、Tavily 搜索及授权的 HTTP MCP 工具。

| 上游已有 | 本仓库二开 |
| --- | --- |
| Supervisor/Researcher、LangGraph状态与调度 | 保留主流程，增量接入五个核心模块 |
| BaseTool、参数Schema、模型接口 | 统一工具结果、错误分类、批内并发、超时和取消 |
| MCP SDK、适配器、旧单服务入口 | 多服务发现、白名单、命名冲突与失败处理 |
| 消息历史、网页摘要和压缩 | 只读证据、精确去重、来源账本、输出完整性和可选输入估算保护 |
| checkpoint/Store | SQLite研究记忆、用户隔离、简单主题检索及工作流读写 |
| 回调、run_id、可选LangSmith | 安全本地JSONL、父子关联、Runtime结果补记及汇总 |

另有 DeepSeek 结构化输出兼容和报告来源/篇幅校验。这些是应用层改进，不是模型训练或模型能力升级。

## 实验效果

**整体判断：流程可靠性和受测交付质量有改善，通用事实准确率尚无结论。** 来源合规、篇幅遵守和固定资料保留已有小样本对照；工具/MCP、记忆和追踪有工程验收。来源合法不等于逐句有据，预设事实覆盖也不能当作任意主题的准确率。

![分阶段实验的约束通过、资料保留与新增成本](docs/assets/evaluation-evidence.svg)

图中A/C来自同一组真实研究，B/D来自另一阶段固定资料；不是一次上游原版对最终五模块的统一对照。完整数值与限制如下。

| 实验层次 | 观测结果 | 解释 |
| --- | --- | --- |
| 来源/交付修复，真实研究2题×2重复/组 | 来源约束0/4→4/4；≤500汉字2/4→4/4；接纳压缩完整3/4→4/4 | 更遵守任务约束，不是事实正确率提升100% |
| 固定重复资料，2次/组 | 压缩输入2499→1011 Token；旧笔记八项覆盖8/8、0/8，新版两次8/8 | 减少重复输入，避免一例协议输出充当笔记；助手复核，非独立评审 |
| 后续紧凑包装，AB/BA四次真实压缩 | 输入每次1011→948 Token，约-6.2%，均完整结束 | 包装开销小幅降低，仍高于早期仅去重816 |
| 固定模型记忆对照 | 相关记忆0→1条，跨用户/无关主题0 | 新增跨任务复用，不证明报告更准确 |
| 固定模型追踪对照 | 输出相同，新增关联日志并定位unknown_tool | 改善本地追溯，不是研究质量指标 |

这些实验使用**不同阶段基线**，不能拼成一次“原版对最终版”的总体提升率。来源修复实验耗时中位数35.630→42.175秒、观测Token合计163800→231640，改善有成本；没有证明普遍提速、省钱或全主题事实正确率提升。

查看[整体评价](docs/project_review.md)、[可分享指标摘要](docs/evidence/summary.json)及[历史报告前](docs/evidence/asyncio_report_before.md)/[后](docs/evidence/asyncio_report_after.md)。样例为历史生成产物，可能有错误，不作为权威知识文档。

## 安装

Python 3.11 为本机已验证环境。

```powershell
git clone https://github.com/daylight1214/DeepResearch-Agent-Runtime.git
cd DeepResearch-Agent-Runtime
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
```

基础安装保留主图、DeepSeek/OpenAI/Anthropic、Tavily、HTTP MCP及既有认证。
其他用途按需安装，已有环境无需卸载依赖：

```powershell
python -m pip install -e ".[dev]"        # 开发和pytest回归
python -m pip install -e ".[legacy]"     # 上游旧版及Exa/Linkup/Azure等搜索能力
python -m pip install -e ".[providers]"  # Groq/Google/Bedrock等模型集成
python -m pip install -e ".[notebooks]"  # Notebook与数据分析
# 同时需要多组时可用：python -m pip install -e ".[dev,legacy,providers,notebooks]"
```

默认直接依赖由35项整理为17项；这是依赖声明精简，未测量安装耗时、磁盘或传递依赖降幅。

## 五模块串联演示：无需密钥

```powershell
python scripts/run_project_demo.py
# 可选保存结果；目录必须全新，默认演示使用临时目录并清理。
python scripts/run_project_demo.py --output-dir logs/project-demo
```

连续运行两个独立任务，使用真实编译主图、本地HTTP MCP、Runtime、上下文、SQLite和追踪，**仅模型回复固定**，不调用外部API。实际结果：两次报告返回、第二次记忆命中1条、MCP initialize/DELETE均10次、两份关联日志、无会话残留。它证明模块协同，不是真实研究质量评测。讲解顺序见[演示指南](docs/demo_guide.md)。

## 最终真实闭环验收

2026-12-14已完成限定官方文档场景的真实双任务验收：DeepSeek实际生成、HTTP MCP实际获取Python官方资料，两报告通过来源/篇幅检查，第二任务召回第一份记忆并进入真实Supervisor，MCP会话10开10关。17次模型请求，观测用量45025 Token；未调用Tavily。

这是功能闭环验收，不是通用准确率或统一原版/最终版A/B。任务B对具体等待操作仍有未充分回答的部分，原始输出及限制均保留。见[最终验收说明](docs/final_acceptance.md)、[可分享摘要](docs/evidence/final_live_acceptance.json)和[任务A](docs/evidence/final_task_1.md)/[任务B](docs/evidence/final_task_2.md)报告。

按下文配置DeepSeek后，可选复现（产生模型用量，必须使用新目录）：

```powershell
python scripts/run_live_acceptance.py --live --output logs/final-live-new --timeout 240
```

## 配置真实研究

首次创建配置；已有`.env`时不要覆盖：

```powershell
Copy-Item .env.example .env
```

编辑四个模型用途和密钥，例如本项目实测使用过的配置：

```dotenv
DEEPSEEK_API_KEY=your_deepseek_api_key
TAVILY_API_KEY=your_tavily_api_key
RESEARCH_MODEL=deepseek:deepseek-flash
SUMMARIZATION_MODEL=deepseek:deepseek-flash
COMPRESSION_MODEL=deepseek:deepseek-flash
FINAL_REPORT_MODEL=deepseek:deepseek-flash
GET_API_KEYS_FROM_CONFIG=false
```

模型名须在自己的账户可用。配置类保留上游OpenAI默认值，需显式设置上述环境变量才切换到DeepSeek。密钥、数据库和运行日志不要提交。

```powershell
langgraph dev --host 127.0.0.1 --port 2024 --no-browser --no-reload
```

`langgraph.json`保留Supabase/OAP自定义认证。普通受保护HTTP请求需有效身份及相应配置；`/ok`为200不代表助手接口可匿名访问，未认证403也不等于模型密钥错误。Studio按其认证流程连接本地服务；当前没有独立中文前端。

不经过浏览器的真实研究验收：

```powershell
# 会产生模型/搜索API用量；指定新输出目录。
python scripts/run_baseline.py --live --output logs/live-demo --timeout 240
```

该脚本直接调用编译图并保存报告/元数据，不等于浏览器登录验收。环境中曾出现较慢冷启动和MCP发现超时，不承诺固定启动或研究时长。

## 可选能力

| 设置 | 作用及边界 |
| --- | --- |
| `COMPRESSION_CONTEXT_FORMAT=compact` | 缩短包装、保留相同数据记录；库默认readable |
| `COMPRESSION_INPUT_TOKEN_BUDGET=24000` | UTF-8代理估算输入上限，含系统/重试提示；不是精确tokenizer或模型总窗口；默认关闭，超限拒绝 |
| `MEMORY_ENABLED=true` | 跨研究记忆，默认关闭；认证服务使用当前用户 |
| `MEMORY_LOCAL_USER_ID=local-learner` | 仅纯本地单用户脚本回退，多用户服务不要共用此身份 |
| `RESEARCH_TRACE_ENABLED=true` | 安全本地JSONL，默认关闭，目录`.research_traces` |
| `SOURCE_ALLOWED_DOMAINS=["docs.python.org"]` | 显式限定某任务来源域，不自动识别官网；空列表不启用来源硬约束 |

环境变量优先于请求配置，修改后需重启。24000只是估算阈值示例，没有完成真实长轨迹统一标定。

## 测试

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
python -m pytest tests/unit tests/integration tests/test_structured_output.py -q --disable-warnings
```

日常命令默认排除标记为`historical`的两项旧实验，新克隆不需要私有快照。
最近收尾的日常回归225项通过，2项历史实验另行通过；失败处理与依赖收口见[代码结构说明](docs/code_structure.md)，MCP文本块来源修复与真实业务结果见[最终验收](docs/final_acceptance.md)。
仅本机保有`logs/refinement/baseline_source`时显式运行历史实验：

```powershell
python -m pytest tests/integration/test_refinement_experiment.py -m historical -q --disable-warnings
```

Git基线提取测试需要完整历史，不适合仅下载源码ZIP。测试数量不代表真实报告语义质量；失败和环境限制保留在阶段记录。

关键研究/报告失败现在抛出安全异常，使运行标为失败；不再把错误文字作为`final_report`返回。
报告输入超限明确返回`context_limit`错误，不静默裁掉证据。来源/篇幅/输出完整性的有限修正和可选记忆故障降级继续保留。

失败前后流程图及9项故障验收见[整体评价](docs/project_review.md#关键失败的前后对照)。

## 结构与材料

```text
src/open_deep_research/
├── deep_researcher.py          # 原工作流及增量接入
├── configuration.py / state.py / source_policy.py
└── runtime/
    ├── runtime.py
    ├── tools/                 # 注册、执行、结果、搜索及工具组装
    ├── mcp/                   # 配置、发现、适配与加载
    ├── context/               # 资料整理、压缩及输入估算
    ├── memory/                # 记录、SQLite与检索
    └── observability/         # 安全回调与汇总
```

- [整体评价与质量边界](docs/project_review.md) / [演示指南](docs/demo_guide.md) / [项目陈述与面试材料](docs/project_pitch.md)
- [Runtime架构](docs/architecture.md) / [MCP](docs/mcp.md)
- [来源与压缩修复](docs/refinement_results.md) / [上下文实验](docs/compression_context.md) / [输入预算](docs/input_budget.md)
- [Memory](docs/memory.md) / [Observability](docs/observability.md)
- [项目上下文](docs/PROJECT_CONTEXT.md) / [学习进度](docs/LEARNING_PROGRESS.md)

未实现通用向量记忆、全节点精确窗口预算、自动分块、生产多租户验收、外部OAuth全链路或独立中文前端。核心版按学习目标收口。

上游提供多Agent研究架构和主要工作流，LangChain/LangGraph/MCP SDK提供基础协议与调度。保留[MIT许可证](LICENSE)及LangChain版权声明；[归档原README](docs/upstream_readme.md)中的历史排名和部署说明不作为本仓库当前成绩。
