# 固定资料下的事实、引用与输入开销基线

本轮开发实验脚本与夹具，生产源码未修改。目标是为下一次上下文改造找到可复现的问题和验收标准；本轮没有 Context Manager 优化处理组，不能写成“上下文管理已完成”或“优化降低了 Token”。

## 1. 为什么先做这轮实验

上一轮来源/压缩修复后，4/4 通过工程检查，但没有逐项检验事实；观测 Token 从 163,800 增至 231,640，同时搜索次数从 8 增至 19。这个结果不能直接证明上下文冗余是成本增加的主因。

抽查上一轮两个 Python 报告，发现其中一份将 timeout 写成“在块退出时取消内部 task”。[Python 3.11 官方说明](https://docs.python.org/3.11/library/asyncio-task.html#asyncio.timeout) 是到期时取消当前任务。另一份同段先说两种机制都向被等待任务注入取消，后又说 timeout 取消当前任务，表述含混。还有“自3.10起就有3.11移植版本”的补充不在本轮固定证据中，记为未获支持，不能据此断言所有第三方 backport 都不存在。

这只是对两个旧报告的定点抽查，不是旧实验全部报告的质量评分。原报告 SHA256、具体片段、核对理由保存在 `logs/context-baseline/review-readable.json` 的 prior_spot_checks；后续仅修复解释文字的中文编码，原产物和评分保留。

## 2. 实验如何控制变量

固定证据集为 `tests/fixtures/context_baseline/asyncio_311.json`，包含本次助手整理的八项证据转述及两个官方页面的具体锚点。转述依据是 [asyncio Task 文档](https://docs.python.org/3.11/library/asyncio-task.html) 和 [异常文档](https://docs.python.org/3.11/library/asyncio-exceptions.html)，没有复制整个网页。标准在模型运行前依据文档制定，复核时未另调用评分模型；本次助手同时参与编写和复核，没有独立人工标注。试验开始前冻结文件和 SHA256。

八项预设标准分别检查：wait_for 取消对象、等待取消完成、timeout 取消时机与对象、转换后异常的捕获位置、3.11 TimeoutError 别名、CancelledError 继承与重新抛出、shield 的调用者表现、timeout 标准库引入版本。

| 条件 | 唯一事实 | 唯一来源 | 工具正文消息 | 工具正文中精确重复字节比例 |
| --- | --- | --- | --- | --- |
| compact 普通历史 | 8 项 | 2 页 | 3 条 | 0% |
| repeated 重复历史 | 同样8项 | 同样2页 | 12 条，即同三组重复4遍 | 75% |

每个工具调用都有唯一 ID 和对应 ToolMessage；保留完整消息协议。两种条件的问题、模型、起始输出预算与来源限制相同，只有历史重复次数不同。两次重复，顺序 compact/repeated、repeated/compact，共4次条件运行。LLM 输出及缓存未冻结，不能由两个重复样本推导总体概率。

每次运行实际调用：

```text
固定 HumanMessage + AI/tool 成对历史
    → 真实 researcher 节点的一次决策探针
        （只观测输入；不执行新工具调用，不将这次回复追加到历史）
    → 同一份固定历史进入真实 compress_research
    → 压缩结果和来源账本进入真实 final_report_generation
    → 保存 report.md、compressed.md、evidence.json
    → 检查工程条件，并另行逐项核对事实
```

本实验没有 Supervisor、实时搜索、网页摘要或业务 MCP；不是完整 Agent 主图端到端评测。Researcher 探针不决定后续轨迹，避免模型生成不同搜索请求破坏控制条件。报告重写保留生产行为并计入用量，本次两组各发生一次额外报告调用，因此共14次真实 DeepSeek 请求，usage缺失为0。

## 3. 开发代码怎样工作

| 文件/入口 | 输入输出与职责 |
| --- | --- |
| `scripts/benchmark_context_baseline.py:load_corpus` | 读取固定事实与出处，拒绝重复/空事实ID |
| `build_history` | 按重复次数构建成对工具历史，事实及URL在artifact独立保存 |
| `input_profile` | 统计角色、消息数、UTF-8字节与完全重复工具正文；不保存提示词、不把字节标成Token |
| `InputEvidence` | 从真实模型回调采集节点归属、输入结构、提供方usage、结束原因和耗时 |
| `run_trial` | 调用三个生产节点，失败保留类型，finally恢复临时工具加载入口 |
| `scripts/analyze_context_baseline.py` | 汇总实际Token，绑定产物hash与八项复核记录，另读上一轮节点账目 |
| `scripts/probe_asyncio_semantics.py` | 用真实事件循环验证关键取消行为；事件门控制清理顺序，避免依赖毫秒级时间精度 |

所有新增脚本、关键测试和数据说明均有中文注释。没有引入新的生产依赖。实验脚本临时替换 get_all_tools 只影响该进程，成功和失败都恢复；未写入 .env、未改正在运行的服务。

## 4. 实际测量结果

2026-12-12，Python 3.11.7、langchain-core 1.9.0、langgraph 1.2.25、langchain-deepseek 1.2.1；三个用途均为 deepseek:deepseek-flash，关闭思考模式。

| 指标 | 普通历史 | 重复历史 |
| --- | --- | --- |
| 条件运行数 | 2 | 2 |
| 现有工程检查通过 | 2/2 | 2/2 |
| Researcher 单次实际输入Token | 1,519 | 3,202 |
| 压缩节点单次实际输入Token | 816 | 2,499 |
| 压缩为DSML工具协议正文 | 0/2 | 2/2 |
| 本次助手核对的笔记事实保留 | 两份均8/8 | 两份均0/8 |
| 本次助手核对的报告完整支持项 | 8/8、8/8 | 5/8、6/8 |
| 全部模型调用数（含报告重写） | 7 | 7 |
| 观测输入Token合计 | 9,843 | 15,694 |
| 观测输出Token合计 | 2,708 | 1,619 |
| 观测Token合计 | 12,551 | 17,313 |

这两个条件是输入压力对照，**不是改造前后版本对照**。重复消息使 Researcher 和压缩输入各增加1,683 Token；不能将75%的工具正文字节重复解释成75%的模型Token可节省。

### 关键失败：stop 不代表有可用研究笔记

重复历史的两份压缩正文均是如下形态，模型元数据均为 stop，输出仅38 Token；程序仍附上真实来源URL账本：

```text
<｜｜DSML｜｜ calls>
<｜｜DSML｜｜ invoke name="fixed_evidence">
... group = 0 ...
```

里面没有八项事实。报告节点随后根据问题、无事实的笔记和URL清单仍生成了一份看似完整的报告，且来源/长度/结束原因检查都通过。笔记中没有提供这些事实，因而不能证明报告依据本次检索证据生成；部分内容可能来自模型已有知识，不能把所有句子直接判成幻觉。

普通历史的两份压缩保留八项事实；重复历史报告中存在“无法判断取消是否成功”的无依据解释，以及缺少取消异常重新抛出或调用者 await 收到 CancelledError 等必要细节。逐项理由可核对 review-readable.json。该复核由本次助手在看到条件名称的情况下，对照固定标准、官方文档和事件循环探针完成，**没有独立人工评审，也没有调用模型对自己的输出打分**；5/8、6/8为保守的完整覆盖核对，不是客观通用研究准确率。

本次重复条件耗时更短、输出Token更少，伴随的是事实笔记丢失，不能称为性能或成本优化。这里也没有隔离“消息格式、重复、缺少结束研究的指令”各自贡献；下一次需要通过边界对照定位并修复，而非将全部原因归于上下文长度。

### 上一轮完整研究的成本账目

以下是原8次完整研究的回调重新汇总，未改原始数据；不与本轮固定资料Token相加。

| 节点/模型用途 | 旧快照调用数→新版 | 输入Token旧→新 |
| --- | --- | --- |
| write_research_brief | 4→4 | 2,920→2,920 |
| supervisor | 12→12 | 34,613→28,402 |
| researcher | 12→18 | 30,789→53,096 |
| researcher_tools下的网页摘要模型 | 15→35 | 28,811→67,538 |
| compress_research | 4→6 | 17,327→31,741 |
| final_report_generation | 4→5 | 17,417→11,969 |

网页摘要阶段单次平均输入约1,920.7→1,929.7，几乎不变；调用次数增加带来更多总输入，其增量38,727约占输入净增63,789的60.7%。这属于账面分解，不证明多出的调用都是冗余，也不证明某个约束导致了全部增长；可能包含不同检索结果和结构化重试。旧日志没有保存全部中间笔记正文，不能由本轮DSML现象倒推旧笔记也全部无效。

## 5. 验收命令、断言和证据

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\DeepResearch-Agent-Runtime\Scripts\python.exe -m pytest tests/unit tests/integration tests/test_structured_output.py -q --disable-warnings --junitxml=logs/context-baseline/regression-reproduced.xml
# 本机Python3.11行为探针，输出须选新文件。
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/probe_asyncio_semantics.py --output logs/context-baseline/semantics-reproduced.json
# 真实模型调用有费用，不调用搜索API；输出目录须为空。
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/benchmark_context_baseline.py --live --repeats 2 --output logs/context-baseline/reproduced
# 分析本轮已有产物与复核；新运行需要重新核对并绑定它自己的产物hash。
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/analyze_context_baseline.py --review logs/context-baseline/review-readable.json --output logs/context-baseline/analysis-reproduced.json
```

实际结果：统一回归 **151 passed, 37 warnings in 21.14s**，无失败/跳过。新增14项用例检查：事实/来源不变、AI/tool完整配对、精确重复计数、错误参数、观测不含合成正文canary、真实节点回调传递、失败恢复、usage缺失披露、协议形态检测、复核hash及标准完整性，以及实际取消语义。纯测量测试不冒充真实模型结果。

补充兼容性标记及夹具说明后，新增用例末次复跑 **14 passed, 26 warnings in 367.69s**，记录在new-tests-final.xml。依赖导入诊断在importlib.get_data读取文件处观察到停顿，之后正常完成；这不是断言失败，也不能据单次线程栈确定唯一原因，该次环境耗时不用于性能分析。未结束其他服务或用户进程。

语义探针9项行为断言全部通过：当前任务到期取消、上下文外捕获、wait_for目标收到取消、清理完成前调用不返回、清理完成后返回、shield目标存活及后续完成、TimeoutError别名、CancelledError继承关系。事件门控制顺序，不把平台计时波动当作失败。该专项探针需Python>=3.11；包原有Python3.10兼容范围未改变。

证据在 `logs/context-baseline/`：

- `fixed/metadata.json`、`corpus.json`、实验器副本：预设配置、材料与生产hash。
- `fixed/{repeat}/{variant}/`：真实报告、压缩正文和节点输入计数/usage。
- `fixed/raw.jsonl`、`completion.json`：所有四次运行，包括工程检查漏过的失败笔记。
- `review-readable.json`、`analysis.json`：逐项依据、产物hash与用量汇总；readable版本修复中文说明编码，标签和hash与原review-text版本一致。
- `semantics.json`、`regression.xml`：实际事件循环探针与测试结果。
- `harness/`、`final_audit.json`：三个脚本的冻结副本及八项最终核对，passed=true，确认14次真实请求和全部usage完整。

首次分析因复核使用原始CRLF文件hash、运行记录使用规范化LF文本hash而拒绝；已另存review-text.json，统一按规范化文本绑定，同时保留原始字节hash。实验报告、笔记和旧初稿均未改写，错误未被当作通过。

夹具初稿provenance中“人工改写”的说明不准确，实验后只纠正了当前夹具的编写者说明；八项事实、问题、来源和评分规则均未改变。运行使用的原文件仍保存在fixed/corpus.json并绑定原hash，见corpus_provenance_correction.json。未来复现按新的文件hash留档，不能宣称该证据集经过独立人工标注。

生产目录所有Python文件的实验前后SHA256一致；未改Runtime/MCP/压缩/报告行为、未重启服务、未推送或覆盖旧实验。git diff --check及新增Python编译通过。logs被Git忽略，本机可复核；公开分享需要整理不含凭据的证据包。

## 6. 下一次开发的明确目标

本轮把泛泛的“上下文可能太长”收敛为一个实际失败：**压缩边界把可继续调用工具的对话当作待总结资料，可能产出协议文本并丢失事实。**

建议下一次只做压缩入口的最小上下文处理：将工具历史投影成只读证据，稳定去重重复证据，显式结束研究模式，保护任务和来源账本，并拒绝“纯工具协议”作为成功笔记。去重与格式隔离应分别对照，不预先承诺哪一项是唯一根因。超预算时明确失败或采用有界策略，不能直接剪掉半个AI/tool对。

验收复用本轮材料和失败历史：八项事实保留、来源不丢、协议文本不被接纳、输入Token与额外调用均记录；短历史不退化，长历史边界可解释。完整输入预算器、长期记忆、业务MCP仍作为单独任务，不因目录规划自动实施。
