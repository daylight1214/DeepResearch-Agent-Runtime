# DeepResearch-Agent-Runtime

基于 [LangChain Open Deep Research](https://github.com/langchain-ai/open_deep_research) 的学习与二次开发项目。保留 Supervisor / Researcher 多 Agent 研究流程，围绕工具、MCP、上下文、记忆和可观测性补齐核心工程能力。新增代码包含中文注释。

**定位：可运行、可解释、可演示的核心版本，不是生产级通用 Agent 平台。** 上游提供研究架构、主工作流和初始实现；本仓库贡献与效果边界如下。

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

| 实验层次 | 观测结果 | 解释 |
| --- | --- | --- |
| 来源/交付修复，真实研究2题×2重复/组 | 来源约束0/4→4/4；≤500汉字2/4→4/4；接纳压缩完整3/4→4/4 | 更遵守任务约束，不是事实正确率提升100% |
| 固定重复资料，2次/组 | 压缩输入2499→1011 Token；旧笔记八项覆盖8/8、0/8，新版两次8/8 | 减少重复输入，避免一例协议输出充当笔记；助手复核，非独立评审 |
| 后续紧凑包装，AB/BA四次真实压缩 | 输入每次1011→948 Token，约-6.2%，均完整结束 | 包装开销小幅降低，仍高于早期仅去重816 |
| 固定模型记忆对照 | 相关记忆0→1条，跨用户/无关主题0 | 新增跨任务复用，不证明报告更准确 |
| 固定模型追踪对照 | 输出相同，新增关联日志并定位unknown_tool | 改善本地追溯，不是研究质量指标 |

这些实验使用**不同阶段基线**，不能拼成一次“原版对最终版”的总体提升率。早期仅改Runtime时，真实研究严格要求两组均1/4。来源修复实验耗时中位数35.630→42.175秒、观测Token合计163800→231640，改善有成本；没有证明普遍提速、省钱或全主题事实正确率提升。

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

## 五模块串联演示：无需密钥

```powershell
python scripts/run_project_demo.py
# 可选保存结果；目录必须全新，默认演示使用临时目录并清理。
python scripts/run_project_demo.py --output-dir logs/project-demo
```

连续运行两个独立任务，使用真实编译主图、本地HTTP MCP、Runtime、上下文、SQLite和追踪，**仅模型回复固定**，不调用外部API。实际结果：两次报告返回、第二次记忆命中1条、MCP initialize/DELETE均10次、两份关联日志、无会话残留。它证明模块协同，不是真实研究质量评测。讲解顺序见[演示指南](docs/demo_guide.md)。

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

本机最近完整回归211项通过。两项历史实验校验依赖未公开的`logs/refinement/baseline_source`；新克隆缺少该快照时运行公开子集：

```powershell
python -m pytest tests/unit tests/integration tests/test_structured_output.py --ignore=tests/integration/test_refinement_experiment.py -q --disable-warnings
```

Git基线提取测试需要完整历史，不适合仅下载源码ZIP。测试数量不代表真实报告语义质量；失败和环境限制保留在阶段记录。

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
