# 最终真实业务验收与阶段收口

验收日期：2026-12-14。

**结论：五模块核心开发及限定官方文档研究场景的真实功能闭环完成，可以阶段收口。** 两个任务使用真实DeepSeek、真实官方页面HTTP请求、本地HTTP MCP、主图、Runtime、Context、SQLite和安全追踪，模型回复没有替换。功能闭环通过不代表报告每个问题均充分回答，也不证明整体事实准确率提高。

## 业务链路与范围

```text
任务A：研究Python asyncio cancellation shield
  → 真实模型生成简述与研究分派
  → MCP发现白名单资料工具 → Runtime执行
  → HTTP获取两个Python3.11官方文档节选
  → 只读压缩、来源校验、报告生成 → SQLite保存

任务B：独立输入中的相关问题
  → 召回任务A记忆 → 参考进入真实Supervisor输入
  → 本轮重新读取官方资料，初始来源账本为空
  → 压缩、校验、新报告与记忆保存

全过程：安全追踪、模型用量、MCP短会话关闭
```

MCP服务在本地临时托管，但资料来自实际访问的官方站点，不是加法工具或固定资料替身。只授权`official__read_asyncio_docs`，不接受模型给出的任意URL。读取以下页面的指定章节，每页最多6000字符；本次实际节选1392、1405字符：

- [asyncio-task：shielding-from-cancellation](https://docs.python.org/3.11/library/asyncio-task.html#shielding-from-cancellation)
- [asyncio-exceptions](https://docs.python.org/3.11/library/asyncio-exceptions.html)

本场景没有调用Tavily或网页摘要模型，没有进行全网开放主题研究，也没有验收Studio登录或外部MCP OAuth。上述能力不作为本阶段核心版收口的新增要求。

## 收尾中发现并修复的问题

此前来源提取只接受字符串ToolMessage。真实SDK将远端字符串包装成`list[text block]`：工具执行成功，来源账本却为空，无法通过后续两来源交付校验。

- 原状态复现：真实本地HTTP MCP成功调用，内容类型为list，来源0条，会话2开2关。记录在`logs/final-acceptance/mcp-source-before.json`。
- 修复位置：`src/open_deep_research/source_policy.py:source_urls_from_messages`，仅展开字符串块/`type=text`块，再沿用明确的SOURCE标题协议与URL规范化。
- 边界保留：AIMessage、失败工具、普通正文URL、非文本块均不提供来源；权威`artifact['sources']=[]`不能被正文绕过。
- 验证：新增3项来源单测、1项真实HTTP MCP接入测试；另有3项验收脚本保护测试。不是为MCP另建一套引用框架。

## 真实运行结果

| 检查 | 任务A | 任务B |
| --- | ---: | ---: |
| 功能检查全部通过 | 是 | 是 |
| 本轮实际获取并引用的页面 | 2 | 2 |
| 报告汉字数（≤500，不是总字符数） | 292 | 273 |
| 相关记忆命中 | 0 | 1，包含任务A保存记录 |
| 成功报告保存到记忆 | 是 | 是 |
| 历史来源未预填入当前账本 | 是 | 是 |
| 只读紧凑压缩、输入估算保护 | 通过 | 通过 |
| 压缩尝试次数 | 1 | 1 |
| 输入估算单位（上限60000） | 10019 | 15260 |
| Runtime工具调用 / 失败 | 1 / 0 | 2 / 0 |
| 根追踪状态 | ok | ok |
| 观测运行耗时 | 96.128秒 | 19.804秒 |

第二任务记忆不仅在数据库里命中，也在模型回调中确认任务A的报告节选进入实际Supervisor输入；该检查只保存布尔值，不保存提示词。重新打开SQLite后仍能检索到研究记忆。

整个验收运行内有4次官方页面HTTP获取、MCP initialize=10、DELETE=10、活动会话0。真实模型请求17次，完成17次，低于20次上限，模型错误0；提供方观测usage为输入37594、输出7431、合计45025 Token。输入估算单位是utf8_bytes_v1代理量，与提供方usage不同，不按该估算推算真实Token或费用。

两任务使用不同问题，模型调用数、缓存/冷启动状态也不同，**不能将第二次更快解释为记忆带来的速度提升**；本轮也没有进行省钱对照。
本次45025 Token也不能与历史来源实验的231640直接比较：题目、资料入口和运行次数均不同。

公开证据：

- [最小验收摘要](evidence/final_live_acceptance.json)：功能检查、用量、来源、章节哈希及报告哈希。
- [任务A原始报告](evidence/final_task_1.md) / [任务B原始报告](evidence/final_task_2.md)：原样复制生成结果，没有编辑答案后冒充模型输出。
- 原始状态、数据库和追踪保留在本机`logs/final-acceptance/live-1/`，不纳入Git。分享摘要不是完整原始数据集。

## 内容复核与限制

开发助手阅读报告进行有限复核，非独立盲评，不给出准确率：

- 任务A围绕所问取消语义、异常处理和任务引用给出答复，并标明未覆盖范围。
- 任务B完成调用者/内部任务取消的比较，但对“具体如何等待仍运行任务”保留未明确，没有充分给出操作步骤。**不能认定全部子问题都已回答。**
- 来源账本证明资料确实取得、引用域名和页面满足约束，不能证明报告每句话均被页面直接支持。
- 记忆进入监督器输入证明接入有效，不证明模型使用记忆后的内容质量更好。

本轮结论是业务功能链路可运行、可追溯、关键边界可验证。通用准确率、逐句引用支持率、统一原版/最终版语义质量A/B及浏览器体验均不在本次证明范围。

## 回归与复现

最终日常回归：**225 passed, 2 deselected, 27 warnings in 60.48s**。两项historical显式运行：**2 passed, 36 warnings in 3.15s**。测试覆盖与耗时不作为内容质量或性能收益指标。

```powershell
# 先按README安装并配置DeepSeek；保持项目.env私密。
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
python -m pytest -q --disable-warnings
python -m pytest tests/integration/test_refinement_experiment.py -m historical -q --disable-warnings

# 会产生真实模型用量；输出目录必须全新，失败不自动重跑。
python scripts/run_live_acceptance.py --live --output logs/final-live-new --timeout 240
```

`run_live_acceptance.py`只改变当前验收进程：单研究员、有限迭代、20次模型启动上限、每任务240秒超时；配置来源域、独立记忆库和本地追踪，关闭额外LangSmith上传。已有`.env`、服务认证和默认运行依赖均不改写。复现结果仍受网络、模型与官方页面变化影响。

当前以学习项目的可运行、可解释、可演示为停止标准。接下来保存版本并练习演示、复述调用链；新的前端或研究能力按实际需求另开任务。
