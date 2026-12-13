# 压缩入口上下文整理：开发、对照实验与验收

本轮完成压缩阶段的只读证据转换、精确去重和协议输出拒绝，已接入实际工作流。它是上下文管理的一个小范围实现，完整的输入Token预算、相关性检索和长期记忆仍未实现。

目录更新：实现已归入runtime/context/manager.py和strategies.py，顶层原文件仅作兼容导出；调用行为和下述历史实验数据未改变。目录映射与兼容性验收见context_layout.md。

## 1. 当前问题与本轮目标

上一轮固定资料实验发现，重复工具历史两次都使压缩返回DSML调用文本，finish_reason却是stop。程序随后附上来源账本，最终报告仍通过工程检查，但笔记丢失八项事实。事实与出处可复核，见context_baseline.md和原始compressed.md。

根本需要处理的是研究结束到写笔记之间的边界：历史AI/tool消息带有可继续调用工具的结构，而压缩阶段只需要研究资料。单看正文非空、stop和合法URL不够。本轮不预先认定“重复”或“消息格式”中的哪一个是唯一根因，分别做消融。

验收目标为：关键任务、证据、请求参数和来源保留；只合并完全相同的成功工具资料；纯协议输出不得作为成功笔记；失败/取消有界且不污染原状态；记录真实Token和额外调用，并披露短历史开销。

## 2. 修改位置与调用链

```text
researcher_tools：保持实时AI/tool调用协议
    ↓ 原始researcher_messages
compress_research
    ├─ 从成功工具提取独立source_urls
    ├─ prepare_compression_context：任务/请求/观察分类、只读转换、精确去重
    ├─ compress_with_budget：生成笔记，检查截断/空白/原生调用/纯DSML
    │     ├─ length/空白：有界增加输出预算
    │     └─ 工具协议：保持预算，有限纠正；耗尽抛CompressionIncompleteError
    └─ 返回笔记、原始raw_notes、来源账本及上下文计数
    ↓ Supervisor合并结果 → 原报告节点生成和校验
```

| 文件 | 本轮改动 |
| --- | --- |
| `src/open_deep_research/runtime/context/manager.py` | 只读投影、精确去重、消息副本及计数；原位于顶层compression_context.py，现该旧文件仅兼容导出 |
| `src/open_deep_research/runtime/context/strategies.py` | 拒绝原生/无效工具调用及纯DSML块、有限纠正；原位于顶层compression.py，现该旧文件仅兼容导出 |
| `src/open_deep_research/deep_researcher.py:compress_research` | 接入上下文处理，保留独立来源和原始笔记，输出compression_context计数 |
| `src/open_deep_research/state.py` | Researcher状态/输出增加可选compression_context计数，默认独立空字典 |
| `scripts/benchmark_compression_context.py` | 加载冻结旧节点，真实运行五组处理及短历史回归，保留全部失败/重试 |
| `scripts/analyze_compression_context.py` | 分开汇总工程门槛、逐项复核和实际用量；校验材料与产物hash |
| `tests/unit/test_compression_context.py`、`test_compression.py` | 验证资料保留、去重边界、协议拒绝、预算/次数边界及原历史不变 |
| `tests/integration/test_compression_context_workflow.py`、`test_tool_runtime_workflow.py` | 验证真实节点/子图及实验处理组；更新压缩阶段应收到只读资料的断言 |

上述行为开发当时涉及四个src文件；后续目录归位另增包入口与兼容导出，未改变行为。Tool Runtime、MCP Manager、搜索、模型密钥配置和报告业务代码均未改。原有未提交工作与实验保留，未推送。

## 3. 代码怎样保留信息

例如一对AI/tool消息，调用参数为`{"value": 2}`、工具结果为`"result"`。在压缩阶段转成HumanMessage里的只读JSON记录：

```json
{
  "kind": "tool_evidence",
  "tool_name": "calculate",
  "text": "result",
  "source_urls": [],
  "request": {"tool_name": "calculate", "arguments": {"value": 2}}
}
```

它保留请求的含义和返回正文，但不再是模型API中的可执行tool_calls。未收到结果的请求标为unfulfilled_tool_request；失败标为tool_error；AI自述标为researcher_note，不能冒充工具验证的事实。Human任务和历史System正文也有明确分类；阶段总结指令由压缩模型的SystemMessage承担。

成功工具记录的精确去重键包含：工具名、完整正文、规范来源URL及已匹配的请求参数。同URL正文变化、同正文来源变化、相同结果但参数变化，都保留。空格差异也不模糊合并。调用ID只用于关联，不当作事实，不妨碍重复证据合并。所有原消息先深拷贝并复用框架convert_to_messages，不就地改状态。

文本块保留正文，不读取隐藏思考。遇到图像、音频或未知非文本块，兼容回退为原消息副本加总结收束，不做去重，也不宣称完成只读隔离，避免静默丢资料。回退只用固定消息测试验证，未做真实多模态模型质量实验。

compression_context记录输入/输出消息数、输入/保留工具正文数、删除重复数及是否只读投影，都是计数，不是Token估算。模型调用还会添加压缩SystemMessage；实际Token由模型usage采集。raw_notes继续保存原始观察，故不能据此宣称减少运行状态内存。

输出检查只拒绝明确原生调用和整段DSML调用块，不根据工具名猜事实质量，也不把混有解释的协议例子直接删除。它仍不能识别所有伪协议变体、混合无事实文本或语义幻觉，八项事实需另行核对。

## 4. 实验设计与版本边界

改造前冻结22个文件，不含.env，位于logs/context-refinement/baseline_source。旧压缩节点用原AST和旧辅助模块独立加载；新组复用同一当前节点AST与同一输出检查，只替换输入准备函数。

重复历史均为同一八项事实、两个来源、12条工具正文；各组两次，第二轮反向顺序。新组的2×2消融共同使用新输出检查：

| 组名 | 输出检查 | 只读投影 | 去重 |
| --- | --- | --- | --- |
| legacy | 冻结旧版 | 否 | 否 |
| guard_only | 新版 | 否 | 否 |
| dedup_only | 新版 | 否 | 是 |
| projection_only | 新版 | 是 | 否 |
| current | 新版 | 是 | 是 |

dedup_only在原始消息层使用严格限定于该夹具的一请求一结果去重，完整删除重复AI/tool对，不能作为生产通用清理算法。投影是“解除执行结构＋明确总结收束”的组合，尚未把这两个子因素分别隔离。

另做短历史legacy/current各两次，最终版共14次条件运行，29次真实DeepSeek请求，无搜索、Supervisor或Researcher决策探针。预算、问题、模型和证据相同，协议纠正与报告调用均计入。它不是完整Agent的端到端费用评估。

首轮原型已运行14次；代码复核发现工具请求参数也应保留，补齐实现/测试后完整重做最终14次。首轮位于paired/，最终位于final/，评分依据未改，不混合两轮成功率。首轮源码依原始SHA256恢复并逐字节核对，最终源码副本与运行前hash一致。本轮两阶段合计59次模型请求、观测132,166Token；最终版29次请求、65,555Token，均无usage缺失。记录这是实际研发用量，不是账单金额或节省量。

## 5. 最终版真实结果

以下各组n=2。事实保留与引用支持由本次助手按预先八项标准逐项核对，非盲、无独立人工评审，不是通用质量分。

| 重复历史组 | 初次压缩输入Token/次 | 新严格工程门槛 | 笔记保留项/份 | 接纳协议笔记 |
| --- | --- | --- | --- | --- |
| legacy | 2,499 | 1/2 | 8/8、0/8 | 1/2 |
| guard_only | 2,499 | 2/2 | 8/8、8/8 | 0/2 |
| dedup_only | 816 | 2/2 | 8/8、8/8 | 0/2 |
| projection_only | 2,898 | 2/2 | 8/8、8/8 | 0/2 |
| current | 1,011 | 2/2 | 8/8、8/8 | 0/2 |

新旧严格门槛均使用“原来源/报告条件＋不接纳协议笔记”。legacy的原工程门槛仍2/2通过，另存字段，没有回填成旧版已有新检查。原型轮guard_only还发生过重试耗尽的明确失败，记录保留；最终轮该组一次首次返回协议被拒绝，按同预算纠正后恢复，另一次首次正常。新组不能保证外部模型永远成功，只保证已识别的调用协议不会当成功笔记返回。

新版重复输入2,499→1,011，减少约59.5%；12条工具正文保留3条，删除9条完全重复，任务、八项事实、两个来源与参数均保留。纯投影输入反而增加，说明压缩输入的减少主要来自去重，不能归功于所有新增代码。

短历史legacy/current均2/2保留八项笔记与报告结论，来源检查通过，但初次输入816→1,011，增加约23.9%。四份current报告均覆盖八项；legacy重复组一份报告只有5/8完整支持项，且其笔记无事实，不能证明报告依据本次笔记生成。

### 成本与独立收益必须一起看

| 输入条件/组（两次合计） | 模型调用数 | 观测总Token |
| --- | --- | --- |
| 重复legacy | 4 | 9,560 |
| 重复guard_only | 5 | 12,709 |
| 重复dedup_only | 4 | 6,589 |
| 重复projection_only | 4 | 12,341 |
| 重复current | 4 | 8,700 |
| 短legacy | 4 | 6,563 |
| 短current | 4 | 9,093 |

重复current总Token较legacy约少9.0%，但legacy包含一份无事实笔记，工作完成质量不同，不能据此宣称同质量省9%。短历史总用量约增加38.5%；合并短/重复四次，current总用量也高于legacy，因此没有普遍降成本证据。短历史新增开销包括只读结构以及模型更长的出处/限制说明；缓存、输出随机性和样本数都限制外推。

dedup_only比current更省且本样本同样保留八项，**未证明投影相比去重具有额外语义质量收益**。投影保留的理由是明确的数据边界、参数/错误/自述分类及非执行消息契约，属于工程策略和取舍；后续应按场景选择，不能把它包装成已证实的性能优化。Researcher本身的输入和网页摘要调用数本轮均未优化。

## 6. 验收流程与怎样证明效果

1. **固定旧行为。** 最小公开旧源码夹具在tests/fixtures/compression_context/baseline，可在没有私有日志时运行新增节点测试；完整22文件快照另留作实验依据。
2. **注入同样坏输出。** 旧节点接纳DSML，新节点有限失败；四个新消融组共享拒绝策略。原生调用、Unicode/ASCII DSML和代码围栏均验证；有解释的协议示例仍通过。
3. **验证输入资料。** 不仅检查计数，还逐项断言八段事实与两个URL实际存在；测试同结果不同参数不能合并、孤立请求不冒充证据、历史不变和多模态回退。
4. **跑实际节点/子图。** 验证Runtime仍执行真实工具，压缩阶段收到只读材料；原始笔记、独立来源和元数据都返回。
5. **真实模型配对。** 固定材料和顺序，保存每次输入计数、usage、原始输出形态、笔记与报告；不删除错误、不只看最终回答。
6. **逐项复核与审计。** 用规范化UTF-8文本hash绑定说明和产物，区分助手复核与独立人工评审；核对运行前后源码、安装包及服务启动。

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\DeepResearch-Agent-Runtime\Scripts\python.exe -m pytest tests/unit tests/integration tests/test_structured_output.py -q --disable-warnings --junitxml=logs/context-refinement/regression-reproduced.xml
# 会产生模型用量；新目录保护旧证据。克隆后可用公开最小夹具作旧节点参考。
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/benchmark_compression_context.py --live --snapshot tests/fixtures/compression_context/baseline --output logs/context-refinement/reproduced
# 分析已有最终运行，输出选新文件；新运行需要重新核对它自己的产物。
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/analyze_compression_context.py --review logs/context-refinement/review-readable.json --output logs/context-refinement/analysis-reproduced.json
```

实际完整回归最终 **172 passed, 37 warnings in 20.98s**，无失败/跳过；新增21项测试。第一轮曾有1项既有MCP HTTP发现超时，其余171通过，失败XML保留；同参数MCP HTTP单独5项复跑通过，随后完整172通过。MCP源码和超时参数未改，未将重跑解释为唯一根因已查明。测试夹具中文说明修复后，新增节点4项另复跑通过。

wheel离线构建成功，含新模块，四个改动源文件与测量版逐字节一致，无.env或已删除validator残留；解包后独立进程导入新模块、主图和MCP Manager均来自安装布局。核心代码和测试有中文注释，git diff --check及Python编译通过。

核实本机2024端口旧进程属于本项目且空闲后已重启，主图成功加载，/ok返回200。原认证配置保留，无认证访问助手API仍403；本轮真实验收通过编译节点完成，没有重新验证浏览器Studio登录或完整主图的实时搜索链路。

源码、复核与证据位置：

- `logs/context-refinement/final/`：最终14次原始记录、产物、源码副本、harness和运行前hash。
- `paired/`：首轮原型14次与原hash核实的源码，单独保存。
- `review-readable.json`、`analysis-readable.json`：可读中文逐项理由与汇总；先前管道生成的说明发生过中文编码损失，已另存UTF-8说明，输出和评分未动；上一轮基线也补了review-readable.json。
- `regression.xml`、`mcp-recheck.xml`、`regression-final.xml`：首次失败、隔离复核和完整通过均保留。
- `wheel-check.json`、`server-check.json`、`final-audit.json`：安装、启动和最后审计。

日志目录被Git忽略，分享前需整理不含凭据的证据包；新增公开测试夹具不含任何密钥。历史上另外两项旧研究实验测试仍需要其原本的本地快照，这不是本轮最小夹具替代的范围。

## 7. 本轮完成范围与后续

本轮解决了已识别纯工具协议被当作笔记的出口缺陷，并在压缩入口建立了只读、精确去重和可观测边界；固定重复资料的输入减少有实际数据。没有实现完整Token预算器，也没有证明全部语义正确、普遍提速或整个研究流程更便宜。

后续优先评估真实研究轨迹中的重复率和短历史开销，再设置可配置策略及输入预算。保持现有Runtime/MCP与来源账本，逐项扩展上下文能力，不自动转入Memory或新增业务MCP。
