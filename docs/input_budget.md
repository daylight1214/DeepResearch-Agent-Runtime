# 压缩入口：紧凑格式与输入预算首版

本轮在压缩入口增加可选的输入估算预算和紧凑只读格式。解决两个已确认问题：旧包装在短历史上有固定开销；精确去重不能控制大量互不重复的资料。保留Supervisor/Researcher主流程，不实现Memory或全节点上下文管理。

## 1. 本轮交付及设计取舍

| 位置 | 职责与输入输出 |
| --- | --- |
| `runtime/context/manager.py` | `prepare_compression_context(..., format_style=...)`选择readable/compact，两者用相同records；任务、请求参数、来源、错误及未完成请求不因缩短包装而删除 |
| `runtime/context/token_counter.py` | `estimate_input_tokens`按UTF-8序列化字节及框架余量估算完整请求；不读取隐藏推理，遇到未知多模态内容明确拒绝 |
| `runtime/context/strategies.py` | `compress_with_budget(..., input_token_budget=...)`在每次创建模型前检查输入，包含系统指令和重试反馈；超限不调用模型，不裁剪独有证据 |
| `configuration.py` | 新增`compression_context_format`和`compression_input_token_budget`；兼容默认值为readable/None |
| `deep_researcher.py` | 接入新配置，成功状态附带估算输入、预算、估算方法标志及compact标志；raw_notes和独立来源账本保留 |

调用链：`compress_research → prepare_compression_context → 组装SystemMessage和资料 → estimate_input_tokens → 通过才创建模型并调用 → 原输出协议检查 → 返回笔记/来源/计数`。重试也重新走预算检查。

估算方法标为`utf8_bytes_v1`，不是DeepSeek精确tokenizer。它偏保守，但无法保证所有语言、特殊符号、提供方模板或多模态的真实Token上界；成功响应的usage才是实际用量。`input_token_budget`仅约束本方法的输入估算，**不是模型总窗口上限**；输出预算仍由原`max_tokens`单独管理，未统一计算窗口中给输出预留的空间。

超限抛`CompressionInputBudgetError`，携带错误码、估算数、预算和已调用次数，不带证据正文。它继承`CompressionIncompleteError`，因此能穿过Supervisor原宽泛兜底，不把被拒绝的研究继续包装为成功报告。非文本资料在关闭预算时保留旧回退；启用预算后无法估算则拒绝。

这是“可解释估算与调用前保护”首版，**不是自动解决长任务**：不裁剪/排序独有证据，不做相关性检索或分块摘要。超预算时明确失败；保护任务/来源的方式是保留或拒绝，而不是在丢失资料后宣称预算优化成功。

## 2. 配置与兼容

库默认仍使用readable，输入预算默认None，保留已有调用方式；用户本地`.env`本轮没有改写。`.env.example`提供显式启用示例：

```dotenv
COMPRESSION_CONTEXT_FORMAT=compact
COMPRESSION_INPUT_TOKEN_BUDGET=24000
```

将其加入自己的`.env`后重启服务才会生效。24000是演示估算阈值，不是DeepSeek官方窗口规格，也不是已在真实长轨迹上标定的推荐值。若仅想缩短包装，可以只设置格式；删除预算变量即恢复不检查输入预算。现有配置环境变量优先于RunnableConfig，试验脚本为保证可比条件会明确控制这两个变量，不输出其他环境内容。

不能通过把`.env.example`整份覆盖到`.env`来启用，以免覆盖现有密钥和用户配置。新增配置可通过`Configuration`和图Schema发现，旧工具Runtime/MCP不改。

## 3. 验收流程及结果

基线为用户已保存的`b4df4d9`，本轮前工作区干净，Git archive保存在`logs/input-budget/baseline.zip`。离线脚本独立加载该提交的旧准备器、压缩策略和节点，并记录哈希，不把新预算逻辑偷偷用于旧版。原177项回归通过；最终新增15项后为 **192 passed, 37 warnings in 22.28s**。

验收顺序和关键断言：

1. 两种格式解析成相同records；原消息不变，八项事实、两个来源保留。证明缩短的是包装，不是依靠删除证据降低输入。
2. 完整请求估算刚好等于阈值可调用；少一个估算单位则在factory前拒绝。证明系统指令计入，而且确实没有发出模型请求。
3. 首轮刚好可放下，但新增重试反馈后超限，只调用一次并明确失败。证明不是只检查第一次。
4. 超长资料/超长任务/非文本输入拒绝，原状态不变；Supervisor不吞掉该失败。证明失败边界、状态一致性及真实接入。
5. wheel源码匹配、独立导入和图加载；本地服务健康检查单独记录。证明安装布局和启动可用，不据此宣称远端研究成功。

离线真实节点对照使用固定模型替身，不调用外部API：

| 场景 | 旧→新完整请求估算 | 旧→新模型调用数 | 结论 |
| --- | --- | --- | --- |
| 短历史 | 4165→3986 | 1→1 | 估算减少179，约4.3%；八项事实/两个来源保留 |
| 重复历史 | 4165→3986 | 1→1 | 两版已有精确去重，本轮收益仅来自包装 |
| 独有长资料 | 96719→96558，阈值6000 | 1→0 | 新版拒绝请求，没有声称完成研究 |
| 超长任务 | 82930→82789，阈值6000 | 1→0 | 不截断任务，明确拒绝 |
| 非文本 | 无可靠估算 | 1→0 | 不按图像URL长度虚构成本 |

四次AB/BA真实DeepSeek压缩条件运行，不搜索、不写最终报告：

| 次序 | 格式 | 实际输入Token | 实际输出Token | finish_reason |
| --- | --- | --- | --- | --- |
| 1-before | readable | 1011 | 905 | stop |
| 1-after | compact | 948 | 802 | stop |
| 2-after | compact | 948 | 647 | stop |
| 2-before | readable | 1011 | 713 | stop |

每次实际输入减少63 Token，约6.2%；四次均首次完成，共6985 Token，usage完整。输出长度和缓存命中不同，样本仅两对，不将总用量/耗时差异归为稳定成本或速度提升。四份笔记由本次助手按固定K1–K8逐项核对均覆盖八项，并包含两个来源；记录绑定输出hash，无独立人工评审，不构成完整报告质量验收。

首次受限联网的四次条件运行均为连接失败，无usage，保留在`live-paired`；联网重跑成功在`live-network`，两者不合并成功率。SDK可能内部重试，回调条数不等于HTTP请求总数；失败无usage不能按零Token补算。

**改善有限：** compact的948仍高于早期仅去重对照816，本轮只降低只读包装的部分开销。真实研究的历史消息正文此前未完整保存，不能从旧usage/笔记重建原始轨迹；本轮没有完成真实长轨迹阈值标定，也没有证明估算对所有输入都准确。

## 4. 自己复现与看证据

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\DeepResearch-Agent-Runtime\Scripts\python.exe -m pytest tests/unit tests/integration tests/test_structured_output.py -q --disable-warnings
# 使用新目录，脚本拒绝覆盖已有证据。
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/benchmark_input_budget.py --output logs/input-budget/reproduced
# 可选真实压缩对照：会产生API用量，需联网和当前模型配置。
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/benchmark_input_budget.py --live --output logs/input-budget/live-reproduced
```

本机证据：`logs/input-budget/paired-final/summary.json`、`regression-final.xml`、`live-network/`、`live-review.json`、`wheel-check.json`及`server-check.json`。日志被Git忽略，代码提交不等于备份原始实验。

下一步应先采集经过脱敏授权的真实轨迹规模，验证估算误差和预算拒绝率，再决定是否增加分块摘要或按证据组选择的策略。完整窗口预算、全节点接入、相关性检索和Memory仍未完成。
