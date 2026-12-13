# 本轮收敛：核心能力保留、来源约束与压缩完整性

本轮从上一轮实验发现的问题出发，保留已有收益证据的 Tool Runtime/MCP 核心，删除无调用价值的封装，修复来源约束和压缩截断。没有同时开发 Memory Manager 或完整 Context Manager，也没有删除此前失败记录。

## 1. 问题与改造价值

上一轮真实研究每版 4 次均生成报告，但按任务的 500 汉字及至少两个官方来源核对，两版都只有 1/4 达标；两版各有 3 次中间压缩 `length`。问题不在工具是否能调用，而在搜索、证据传递和交付约束没有落实。

| 原有行为 | 本轮改变 | 验收标准 |
| --- | --- | --- |
| “只用官方来源”依赖模型遵守提示 | 显式域配置 → Tavily include_domains → 返回后解析 host 再过滤 | 假后缀域、userinfo、未授权域不能进入证据清单 |
| 引用依赖模型从摘要记住链接 | 真实搜索结果写 artifact，来源作为独立状态传到报告 | 不从 AIMessage/思考收集 URL；同页不同锚点只计一个 |
| 模型返回正文就接纳压缩，未检查 length | 紧凑笔记要求，截断/空白输出有界重生成 | 截断不进入下游；耗尽预算明确失败，不拼接半句或删历史 |
| 最终报告未强制核对引用、字数和结束原因 | 校验后有限重写，仍失败则抛明确异常 | 不通过截字或补造链接凑达标 |
| 一个私有校验函数占一文件；留有未使用入口 | 合并 validator，删除无调用包装与 list_tools 方法 | 错误分类、超时、取消、并发、artifact 契约保持 |

保留 Runtime 入口、Registry、Executor、ToolResult，因为它们分别承担批次取消/顺序、名称索引、执行控制、模型消息协议。保留 MCP 配置、Manager 和 adapter，尤其保留经真实 HTTP 测试发现有必要的 SDK 取消清理逻辑。删除这些核心不能仅凭“没有普遍提速”决定。

## 2. 真实调用链与代码位置

```text
Configuration：来源域、引用数、字数、重写/压缩预算
    ↓
Researcher → researcher_tools → ToolRuntime（保留已验证的执行边界）
    ↓
tavily_search_async：请求 include_domains
    ↓
tavily_search：域名后置检查 → 摘要 → ToolMessage(content, artifact.sources)
    ↓
compress_research：仅从成功工具提取 URL
    → compress_with_budget：紧凑压缩 → 判断 length/空白 → 有界重生成
    → compressed_research + source_urls + attempts/budget
    ↓
supervisor_tools：合并来源账本；压缩失败继续向上抛出
    ↓
final_report_generation：先检查证据数，再写作、校验、有限重写
    ↓
通过才交付；来源不足/修正耗尽则明确失败
```

- `src/open_deep_research/source_policy.py`：域名和 URL 规范、真实来源提取、报告引用核对；纯函数，无新网络层。
- `src/open_deep_research/compression.py`：只负责压缩输出完整性和预算上限，不负责模型密钥、检索或长期记忆。
- `src/open_deep_research/utils.py`：真实检索处双重过滤、构建 artifact；普通 `.ainvoke(args)` 仍返回正文，完整 tool_call 返回含 artifact 的 ToolMessage。
- `src/open_deep_research/deep_researcher.py`：接入 Researcher、压缩、Supervisor 和报告节点；新任务清空来源账本；删除未使用的 `execute_tool_safely`。
- `src/open_deep_research/state.py`：独立来源状态和压缩调用元数据。预算字段是允许输出上限，实际 Token 从模型 usage 采集。
- `src/open_deep_research/configuration.py`、`.env.example`：显式可配置入口，默认不限制来源域，保持一般研究兼容。
- `runtime/tools/executor.py`、`registry.py`：内联外层结构校验、删除无调用方法；`validator.py` 已删除。`scripts/benchmark_tools.py` 兼容提取新旧不同数量的调度函数，历史 Git 实验仍可执行。

新增/修改核心代码及测试均含中文注释。优先阅读 source_policy → compression → deep_researcher 的接入点，再看测试中的输入和断言。

## 3. 怎样使用来源约束

按任务通过请求配置设置，例如 Python 官方文档任务：

```json
{
  "configurable": {
    "source_allowed_domains": ["docs.python.org"],
    "source_min_citations": 2,
    "report_max_cjk_chars": 500,
    "report_max_revisions": 2,
    "compression_model_max_tokens": 3072,
    "compression_max_output_tokens": 8192,
    "compression_max_attempts": 3
  }
}
```

MCP 官方文档任务把域改为 `modelcontextprotocol.io`。也可通过同名大写环境变量配置，列表必须是 JSON 数组；环境变量优先于运行请求，因此要切换任务时应检查进程环境，避免旧白名单覆盖新配置。不要把所有主题永久锁到一个领域。

空域列表不启用报告来源硬约束；自然语言“官方来源”不会自动推断全球官网。程序只核对用户授权域及实际检索页面，不证明网站归属和逐句事实。`report_max_cjk_chars` 计算汉字数，不是总字符数或 Token 数。压缩约 800 汉字是笔记目标，报告的 500 汉字是另一个阶段的硬限制。

压缩预算从 `min(compression_model_max_tokens, compression_max_output_tokens)` 开始翻倍，默认最多 3 次、不超过 8192；完整输出立即停止。提高预算可能增加费用，不能把允许预算写成实际消费量。报告默认最多修正 2 次，并受原有总重试循环上限约束。来源不足提前失败，写作重试无法制造新证据。

## 4. 验收分层与复现

1. **精简等价性**：与本轮改造前冻结快照比较 AST，确认校验表达式和执行器其他逻辑等价；去掉未使用 list_tools 后 Registry 逻辑等价。14 个不同输入的新旧校验结果一致。脚本和结果在 `logs/refinement/verify_cleanup.py`、`cleanup_check.json`。
2. **纯逻辑单元测试**：35 项来源用例、16 项压缩用例，验证假域、非法 URL、未检索路径、同页锚点去重，以及截断/空白、翻倍/上限、异常/取消和历史不变性。
3. **实际节点集成**：过滤必须发生在摘要前；搜索请求带域条件；来源通过 Supervisor；压缩失败不得被旧兜底吞掉；报告违规后重写或拒绝；缺来源不调用写作模型。
4. **实验器校验**：同样的固定 length 响应，冻结旧节点接纳、新节点失败；同样配置下，旧报告节点忽略来源、新节点拒绝无证据交付。证明处理组确有差异。
5. **真实研究配对**：2 个同主题 × 2 次重复 × 旧/新两版，共 8 次 DeepSeek/Tavily 调用链。旧版本取本轮前工作区快照，不把上一轮 Git 基线当作本轮前版本。顺序 AB/BA，起始预算相同，新增重试的实际用量计入。每次报告、回调、错误、Token 和耗时全部保留。

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\DeepResearch-Agent-Runtime\Scripts\python.exe -m pytest tests/unit tests/integration tests/test_structured_output.py -q --disable-warnings --junitxml=logs/refinement/regression-reproduced.xml
# 离线精简核对；依赖本机保存的改造前快照。
.\DeepResearch-Agent-Runtime\Scripts\python.exe logs/refinement/verify_cleanup.py
# 会产生模型和搜索用量；必须指定一个新的空目录。
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/benchmark_refinement.py --live --repeats 2 --timeout 180 --output logs/refinement/reproduced
```

快照在 `logs/refinement/baseline_source/`，19 个文件均有 SHA256，不含 .env。旧图及旧 utils 独立加载；共享当前依赖、兼容配置/状态及等价精简后的 Runtime，不能称为两个纯历史安装包比较。实验器、配置与源码 hash 在 `logs/refinement/paired/metadata.json` 和 `harness/`，旧实验仍在 `logs/experiments/`，没有覆盖。logs 被 Git 忽略，本机可复核；分享前需另行整理不含凭据的证据包。

## 5. 实际结果

2026-12-12 全部执行完成，没有删除、替换或重跑失败样本。生产源码在实验期间及结束后的 SHA256 均一致，四个模型、同主题两版配置一致，usage 缺失为 0；复核见 `logs/refinement/audit.json`。

| 指标 | 本轮改造前快照（4 次） | 本轮改造后（4 次） |
| --- | --- | --- |
| 生成非空报告 | 4/4 | 4/4 |
| 全部工程检查通过 | 0/4 | 4/4 |
| 来源硬约束通过 | 0/4 | 4/4 |
| 报告不超过 500 汉字 | 2/4 | 4/4 |
| 所有接纳的压缩均正常结束（按 run） | 3/4 | 4/4 |
| 压缩模型 length 调用数 | 1/4 次压缩调用 | 0/6 次压缩调用 |
| 所有 run 耗时中位数 | 35.630 秒 | 42.175 秒 |
| 观测输入 Token 合计 | 131,877 | 195,666 |
| 观测输出 Token 合计 | 31,923 | 35,974 |
| 观测 Token 合计 | 163,800 | 231,640 |
| Tavily 工具调用数 | 8 | 19 |

每个主题各两次，旧/新分别如下；“有效引用数”只计实际检索且域允许的不同页面，单靠该数量不能证明报告的所有链接都合法。

| 主题/重复 | 旧：有效引用/汉字/总检查 | 新：有效引用/汉字/总检查 |
| --- | --- | --- |
| MCP / 0 | 0 / 1066 / 未通过 | 3 / 230 / 通过 |
| MCP / 1 | 3 / 402 / 未通过（另有未授权域链接） | 6 / 365 / 通过 |
| asyncio / 0 | 1 / 470 / 未通过 | 3 / 310 / 通过 |
| asyncio / 1 | 0 / 621 / 未通过 | 2 / 295 / 通过 |

**解释：** 这组任务的来源、字数和压缩完整性有改善证据。新版没有靠提前报错减少失败报告，4 次都生成并通过了工程检查。与此同时，检索和研究子任务实际数量不同，报告模型在一个新版 run 中调用了两次；新增约束有实际代价。耗时中位数约增加 18.4%，观测 Token 总量约增加 41.4%。不能将其宣传为省钱、提速或已经提升总体研究质量；Token 合计不等于账单金额，未控制缓存命中与实时检索/LLM 随机性。

这不是上一轮固定数据的重新评分：上一轮两版严格任务检查均 1/4；本轮冻结的是二开后的当前工作区，重新执行实时搜索和模型，所以旧组再次运行的 0/4 不与此前 1/4 矛盾。本轮“全部工程检查”额外要求压缩完整、每条引用都满足来源策略，并保留原有节点/工具等检查，不能将两个口径混为一个提升率。

本轮真实新版 6 次压缩均首次正常结束，没有触发预算翻倍；因此真实数据证明紧凑压缩在这组输入下避免了截断，**真实网络下的截断后重试恢复尚无样本**。翻倍恢复、预算/次数耗尽及取消由离线故障注入验证。没有通过“预算上限变大”冒充实际消耗或重试收益。

验收其他结果：

- 统一回归：**137 passed, 37 warnings in 21.43s**，无失败/跳过；记录在 `logs/refinement/regression-final.xml`。包含既有 MCP 真实本地 HTTP 场景，外部模型仅在配对实验中实际调用。警告为现有 Pydantic/LangGraph 弃用接口，旧快照构图增加了相同警告的触发次数。
- 精简核对：3 项 AST 等价检查与 14 个差分输入全部一致，`cleanup_check.json` 的 passed=true。
- 安装包：`pip wheel --no-index --no-deps --no-build-isolation` 成功；新 compression/source_policy 在包内，删除的 validator 不在包内，无 .env；解包后新进程确认 5 个核心模块从安装布局导入，`wheel-check.json` 通过。构建前只移除了已删除源文件对应的陈旧 build/lib/validator.py，防止旧缓存残留进包。
- 本地服务：确认 2024 端口的旧进程属于本项目且关闭热重载后重启，主图导入成功，`/ok` 返回 200；本地图 Schema 含 6 个新增配置。现有认证保持不变，未认证访问助手 API 仍返回 403，因此没有把 HTTP 助手 Schema 检查写成通过；见 `server-check.json`。本轮完整真实研究通过直接调用编译图验收，未重新执行浏览器 Studio 登录流程。
- `git diff --check` 通过。保留所有原有未提交改动，无推送、重置或旧实验删除。

## 6. 结果边界和下一步

“来源可追溯、输出未被模型截断”是工程交付约束，不等于研究结论正确。两个不同页面不等于两个独立机构；允许域也不代表自动完成网页归属认证。搜索找不到足够证据会失败，应补检索而不是放松成虚构引用。

本轮没有输入 Token 级 Context Manager、事实语义评分、长期记忆、全局限流或外部业务 MCP 认证。下一步先人工抽查报告的逐项事实与引用支持关系，建立固定资料集和更多任务的回归；再决定是否确有必要引入完整上下文管理。演示时既展示正常路径，也展示“证据不足明确失败”和“截断耗尽不交付”。
