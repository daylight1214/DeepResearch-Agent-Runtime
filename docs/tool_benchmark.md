# Tool Runtime：调度层前后重复实验

综合结论与真实研究配对实验见 [benchmark_results.md](benchmark_results.md)。验收后脚本增加 `--output-dir` 和防覆盖检查；下文未指定目录的命令是当次实际执行记录。重新运行请使用新的输出目录，避免覆盖原始失败数据。

2026-12-12 实测。7 个预先指定的离线场景，每场景 30 对 AB/BA，共 420 次 trial；另外独立执行 100 次计时校准和 30 对放宽 deadline 的补充实验。原 420 条记录与 summary 保留不动。这里只比较工具调度层，不能视作研究报告质量、线上成功率或整体性能评估。

最清晰的结果是：未知工具不会再使同批健康工具失去执行机会；非法参数和执行异常产生稳定错误分类；虚构异常标记不再进入模型可见结果；并发上限确实生效，但增加了批次延迟。父级取消在旧版和新版都通过。10ms deadline 场景暴露了当前 Windows 环境的计时边界，新版把健康工具也取消了，不能宣称该场景整体改善。

## 实验边界与复现

```powershell
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/benchmark_tools.py --repeats 30
```

命令退出码 0，完成全部 420 次 trial。未调用模型、搜索、MCP 或网络；未读取 `.env`。只新增实验脚本与本报告，不修改生产实现。

- A：从 Git `be9e0f3` 实际提取 `execute_tool_safely`、`researcher_tools` 两个函数的 AST，未重写旧逻辑。
- B：从工作区实际提取同名两个函数。其依赖当前 `ToolRuntime` 实现。
- 两者共享当前 `Configuration`、Python、LangChain/Pydantic 等依赖、调用参数和工具构造方式。它是调度层消融，不是将历史整个仓库与当前整个仓库分别运行。
- `get_all_tools` 返回受控的 `StructuredTool`；真实 `ainvoke`、参数 Schema 验证、工具执行、错误转换、并发和取消均运行。AIMessage 没有 native search，因此两种 native search 探测在夹具中固定为 False。未覆盖模型、完整图、同步线程工具及外部服务。
- 每场景偶数轮 AB、奇数轮 BA，每轮两版本都重建工具对象、活动计数器和 Runtime；没有跨轮复用结果。第一轮冷启动保留，未剔除异常值。场景顺序固定，AB/BA 交替只减轻顺序影响，不能消除系统噪声。
- 同一场景和版本各 30 次是同一种合成任务的重复，不是 30 种不同任务。没有显著性检验，没有外推总体收益，也没有跨场景汇总成一个“成功率”。

证据文件：[`raw.jsonl`](../logs/experiments/tools/raw.jsonl) 首行是 metadata，后续 420 行是 trial；[`summary.json`](../logs/experiments/tools/summary.json) 包含分组结果、全部依赖版本、源代码片段、SHA256 和环境信息。日志通常受 Git ignore 管理，需保留本地证据或显式选择归档方式。

开始时 HEAD 是 `be9e0f39bf25218b8069dcddb3543ed13c66493f`，新版生产改动尚未提交，因此不能只靠 HEAD 识别 B。metadata 记录当前 Configuration、Runtime 各源码文件和执行当时本脚本的 SHA256；原实验后脚本增加了独立补充入口，原 metadata 中的脚本 hash 对应补充入口加入前的快照，不应与最终脚本混淆。两个调度函数片段的 SHA256 分别为：

```text
A b3d54c8165bf22995dbf4e760d0ff98d1e1b9002d768702bd710902a57a59add
B 81121b003b0b497fa1b147570a2eb192e58e2ed577bfc9f291c5b658358b0f8f
```

环境为 Windows、Python 3.11.7，`langchain-core==1.9.0`、`pydantic==2.14.4`、`langgraph==1.2.25`。完整依赖以 metadata 为准。

## 夹具与判断口径

正常工具接受 `value: int`，请求 `value=1`，异步请求 `sleep(0.005)` 后返回 `ok:<name>:1`。正常容量场景提交 8 个工具，A 原有无界 gather，B 的上限设为 8；资源治理场景仍提交 8 个，但 B 的上限改为 2。其余混合场景含 3 个健康工具和 1 个故障调用。

未知工具排在调用列表首位。这既精确触发旧版字典查找 KeyError，也避免在列表构造中先创建部分未 await 协程。非法参数是 `value="not-an-integer"`，由真实 Schema 验证拒绝。执行异常携带固定虚构 canary；它不是任何真实密钥。

超时场景慢工具请求 `sleep(0.03)`，B 配置执行 deadline 0.01 秒，A 接收同一配置但旧逻辑没有实现该策略。除该场景外两版本都接收 0.5 秒工具超时配置。所有 trial 统一使用 0.5 秒实验 watchdog，它只负责防止实验无限等待，不算旧版具有工具 timeout。父级取消场景改为 4 个请求 `sleep(0.03)` 的工具，等待 4 个工具均已进入后取消父批次。

节点退出后，两版本都等待相同的 0.05 秒 settle 窗口，再观测工具活动数，并在 `finally` 中取消、await 本轮残留任务。全部 trial 的 `active_after_settle` 和 `active_end` 都为 0，实验 watchdog 没有触发。固定窗口是观测规则，不能证明任意长期外部资源都得到释放。

指标含义：

- `node_returned`：节点产生 Command；错误文本作为 ToolMessage 返回也算“返回”，因此不能等同成功。
- `expected_contract_met`：正常输出完整、健康工具结果全部交付、指定错误具有正确 code 和 `status="error"`、没有 canary 透出、相关并发约束满足、资源计数归零。父级取消则要求 CancelledError 传播和资源归零。旧版未实现的新契约会如实记失败，不意味着它所有业务调用都失败。
- 健康完成率：settle 结束时实际完成的健康工具数/提交的健康工具数；健康交付率另外检查节点输出是否含正确结果。取消场景的目标是传播取消，不能用健康完成率衡量成功。
- 分类率：指定故障是否得到相应结构化错误 code 和 error status；旧版普通错误字符串仍有提示作用，但不满足这个机器可判定契约。
- 泄露率：仅判断异常 canary 是否出现在模型可见 ToolMessage 内容。没有检查全部日志通道，不代表完整安全审计。
- `dispatch_ms`：从节点任务开始至返回/异常/取消传播结束，包括节点内部 Runtime 构造与资源清理；不含工具夹具构造、AST 加载或外部 settle。`observation_ms` 包含 dispatch、settle 和最终实验清理。
- p50/p95 使用 nearest rank：排序后索引 `ceil(p*n)-1`；n=30 时分别取第 15、第 29 个观测。成功和失败按 `expected_contract_met` 分组，空分组保留 null；原始 summary 另提供按节点是否返回分组的耗时。没有把失败的快速退出当作加速。

## 实测结果

表中每格均是 A → B；每版本、每场景 n=30。健康比例取消场景不用于判断完成。

| 场景 | 节点返回次数 | 满足预定契约次数 | 健康完成率 | 正确分类次数 | 其他观测 |
| --- | --- | --- | --- | --- | --- |
| normal_equal_capacity | 30 → 30 | 30 → 30 | 100% → 100% | 不适用 | 两者 peak=8 |
| bounded_concurrency | 30 → 30 | 0 → 30 | 100% → 100% | 不适用 | peak 8 → 2；违反上限次数 30 → 0 |
| unknown_mixed | 0 → 30 | 0 → 30 | 0% → 100% | 0 → 30 | A 的 30 次节点异常均为 KeyError |
| invalid_args_mixed | 30 → 30 | 0 → 30 | 100% → 100% | 0 → 30 | A 返回错误字符串，B 返回 invalid_arguments |
| execution_error_mixed | 30 → 30 | 0 → 30 | 100% → 100% | 0 → 30 | canary 透出次数 30 → 0 |
| timeout_mixed | 30 → 30 | 0 → 0 | 100% → 0% | 0 → 30 | B 同时取消了全部健康工具，不能算契约成功 |
| parent_cancel | 0 → 0 | 30 → 30 | 不用于判断 | 不适用 | 两者均传播取消，活动数归零 |

未知工具混合场景的健康工具共有每版 90 个请求，A 全部未进入，B 全部执行且结果交付。其他非取消场景的健康交付比例与表内完成比例相同。执行异常 canary 分母每版 30 次，不是所有 210 次调用批次。

下表列 dispatch p50 / p95，单位 ms。成功/失败是预定契约口径，不能跨口径比较成性能提升。

| 场景 | A 契约成功 | A 契约失败 | B 契约成功 | B 契约失败 |
| --- | --- | --- | --- | --- |
| normal_equal_capacity | 17.977 / 25.550 | — | 17.324 / 24.647 | — |
| bounded_concurrency | — | 17.121 / 26.759 | 62.423 / 71.465 | — |
| unknown_mixed | — | 0.162 / 0.569 | 14.490 / 24.933 | — |
| invalid_args_mixed | — | 21.060 / 24.813 | 2.431 / 6.553 | — |
| execution_error_mixed | — | 20.041 / 24.556 | 20.876 / 24.147 | — |
| timeout_mixed | — | 22.161 / 52.737 | — | 2.155 / 4.264 |
| parent_cancel | 1.959 / 3.433 | — | 1.956 / 3.506 | — |

同容量正常场景中位数只差约 0.652ms，不能由此证明 Runtime 更快，也不能精确分离 Runtime 自身开销。资源治理场景从 8 个同时活动降到 2 个，代价是本次中位数从 17.121ms 增到 62.423ms；这是容量与延迟的取舍。未知工具 A 的快速失败没有完成工作，不能与 B 完成工作后的时间直接算速度收益。

## 10ms deadline 的实际边界

额外只读计时探针确认：`time.get_clock_info('monotonic')` 使用 `GetTickCount64()`，resolution=0.015625 秒；当前 `ProactorEventLoop._clock_resolution` 同样为 0.015625 秒。`perf_counter` 使用 `QueryPerformanceCounter()`，resolution=0.0000001 秒。

```powershell
.\DeepResearch-Agent-Runtime\Scripts\python.exe -c "import asyncio,time; a=asyncio.new_event_loop(); print(time.get_clock_info('monotonic')); print(time.get_clock_info('perf_counter')); print(type(a).__name__, a._clock_resolution); a.close()"
```

这些 clock 信息只提供计时边界的线索，不能直接当作事件循环 timer 精度的实测值。原实验还出现健康工具请求 sleep(5ms) 而节点墙钟不到 5ms，以及请求 sleep(30ms) 而节点墙钟约 22ms；不能把请求 sleep 时长视为已经兑现的精确延迟。下节另用 100 次实际 sleep 延迟测量补充证据。

在这组参数下，新版慢工具正确得到 timeout，但所有健康调用也被取消，健康完成率 0/90，契约成功 0/30。此结果保留原样，没有调整 deadline、改事件循环或剔除样本。它证明该极短配置在当前环境不可用，不能据此声称日常网络工具的合理秒级 timeout 也会失败。若后续检验秒级预算，应另建明确标记的实验，不覆盖本次原始数据。

父级取消 B 有 2/120 个健康工具先完成，A 为 0/120；实际成功条件仍是取消传播和活动归零，两版均通过。该竞态也提示取消不保证撤回已经完成的工作。

## 独立计时校准与放宽 deadline 补充

原 10ms 实验完成并发现失败后，追加以下命令。它使用独立文件，未重跑或覆盖原结果，也没有修改原通过判据。

```powershell
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/benchmark_tools.py --supplemental --repeats 30
```

命令退出码 0。首先用 `perf_counter` 测量同一事件循环中连续 100 次 `await asyncio.sleep(.005)` 的实际耗时。p50=15.427ms，p95=16.157ms，max=20.288ms；全部原始 100 个值、平台 clock 信息保存在 [`timer_calibration.json`](../logs/experiments/tools/timer_calibration.json)。这是实际唤醒延迟的分布，不能当成所有任务和所有时点的 timer 精度保证。

随后执行 `timeout_mixed_relaxed`：健康工具仍请求 sleep(5ms)，慢工具改为 sleep(300ms)，执行 deadline 改为 100ms，两个版本的实验 watchdog 均为 1 秒。继续使用 30 对 AB/BA、新建夹具、相同 50ms settle 与 finally 清理。结果保存在 [`supplemental_raw.jsonl`](../logs/experiments/tools/supplemental_raw.jsonl) 和 [`supplemental_summary.json`](../logs/experiments/tools/supplemental_summary.json)，不与原 420 条合并统计。

| 补充场景指标 | A | B |
| --- | --- | --- |
| 节点返回 | 30/30 | 30/30 |
| 满足预定超时契约 | 0/30 | 30/30 |
| 正确 timeout 分类 | 0/30 | 30/30 |
| 健康工具完成与结果交付 | 均 90/90 | 均 90/90 |
| peak | 4 | 4 |
| active_after_settle / active_end 最大值 | 0 / 0 | 0 / 0 |
| dispatch 契约成功 p50 / p95，ms | — | 100.559 / 117.319 |
| dispatch 契约失败 p50 / p95，ms | 311.349 / 318.148 | — |

慢工具 A 全部自然完成，B 全部被取消并返回 timeout；健康工具 B 不再被误取消。更宽的预算和慢工具间隔下，当前夹具满足预期；校准同时表明本平台 5ms sleep 的实际延迟通常已超过原 10ms deadline。这支持原参数过紧的解释，但补充同时调整了 deadline 和慢工具延迟，没有单独隔离所有平台调度原因，不能断言证明唯一根因。原 10ms 场景的 B 契约失败 30/30 仍然成立。

## 能解释的成果与限制

这次本人二开补充的是调度边界的稳定错误协议、批内限流、异步 deadline 与错误内容屏蔽。参数 Schema 验证和工具 ainvoke 来自现有 LangChain，不能说是本人重写了参数验证系统；旧版已有 gather 并发与父取消传播，不能把这些原有能力全部算作新增。

可以复述的证据链是：旧版 `tools_by_name[name]` 在构建批任务前抛错 → 新版先产生 unknown_tool 结果 → 同批 90 个健康调用得到执行与交付；旧版异常文本含虚构 canary → 新版固定安全错误协议 → 30 次注入均未进入 ToolMessage；新版 Semaphore 把峰值压到 2 → 本次批次延迟增加。超时场景和取消场景也如实保留了没有改善或存在限制的结果。

未验证真实研究质量、任意参数 Schema、同步线程终止、全局限流、重试策略、生产长期资源泄露或所有敏感日志路径。真实研究 AB 应单独记录，不能与这些合成夹具合并成一个收益数字。
