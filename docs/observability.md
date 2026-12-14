# 轻量可靠性与可观测性核心版

本轮解决“实验记录分散、一次研究难以统一定位节点/模型/工具失败”的问题。复用LangChain回调及原ToolResult，不引入追踪服务、数据库或监控面板。

## 1. 原有能力与本次补充

框架已经提供run_id、父子回调与可选LangSmith；Tool Runtime已有耗时和安全错误码，前几轮脚本也有用途各异的回调。本次二开不是发明这些能力，而是统一保存为本地安全JSONL、提供汇总，并补记Runtime已经处理而SDK可能未抛出的错误（如unknown_tool）。

| 位置 | 职责 |
| --- | --- |
| `runtime/observability/tracer.py` | ResearchTracer复用回调关联父子span、记录安全事件；configure_tracing按进程环境启用 |
| `runtime/observability/metrics.py` | summarize_trace汇总根状态、节点耗时、失败span、Runtime错误及可取得的模型usage |
| `runtime/runtime.py` | 有追踪handler时补记最终工具结果，记录已处理错误和取消；无handler沿用原执行入口 |
| `deep_researcher.py` | 主图编译后可选挂接handler，保持CompiledStateGraph类型 |
| `scripts/run_trace_demo.py` | 不收费前后演示，或通过--summary查看已有JSONL |

每次根图调用使用框架UUID作为统一run_id，节点、模型和工具各自拥有span_id，通过parent_span_id关联。根运行写一份文件；重复的内部Runnable链只用于关联，不全部落盘，避免日志过密。共享handler的并发根调用写入不同文件，根结束后释放内存关联。

日志白名单只包含UUID、时间、固定节点名、状态码、耗时及数值usage。内置工具名称可读；动态工具名仅记external_tool及短SHA256指纹，防止名称本身夹带资料。**不写入提示词、输入参数、模型正文、报告、异常原文、thread_id或用户身份。** 该承诺只覆盖本模块JSONL，不改变其他已配置回调/服务端日志的策略。

SDK工具span和Runtime最终结果是两个层次：例如工具超时会使SDK协程取消，但Runtime结果是timeout；未知工具可能没有SDK span，但有Runtime结果。汇总时Runtime调用数不与SDK工具数相加。可恢复工具失败不意味着根调用失败；根status描述框架调用是否返回，**不代表报告质量或业务约束一定合格**，模型/工具失败可在failed_spans中另查。

模型usage仅读取响应中的数值字段，缺失/多候选不明确时记None和usage_missing。没有实际模型usage的固定演示不能按零成本实测数据记账。节点可能嵌套，其耗时不相加当整次耗时，整次耗时取根调用。

## 2. 验收及实际效果

基线为已提交的2367e13，任务开始工作区干净，Git archive保存在logs/observability-core/baseline.zip。前后实验使用同一真实Researcher子图和本地工具、相同固定模型回复，仅切换handler；两组都包含未知工具失败后继续研究并压缩完成的轨迹。

| 检查 | 关闭追踪 | 开启追踪 |
| --- | --- | --- |
| 研究笔记输出 | 固定笔记 | 相同固定笔记 |
| 本地关联运行日志 | 0份 | 1份 |
| 可见节点执行 | 本地统一日志无记录 | 5次，含两次researcher/两次researcher_tools/一次压缩 |
| 可见模型调用 | 本地统一日志无记录 | 3次，usage缺失明确标记 |
| 可见Runtime工具调用 | 本地统一日志无记录 | 3次 |
| 可定位错误 | 需另看工具结果/已有回调 | researcher_tools中的1次unknown_tool |
| 根状态 | 研究正常返回 | ok，工具失败仍独立可见 |

这证明“可本地串联并定位执行事件”的功能改善，不证明加速、省Token、真实研究质量提升，也不宣称此前框架或LangSmith无法定位。

新增7项测试覆盖：真实图关联、模型数值usage、未知工具补记、故障和取消、超时结果、并发根隔离、缺失usage、敏感标记不落盘、目录不可写的降级、已有回调兼容、自动开关及项目真实子图演示。初批6项通过；补项目子图测试后纳入完整回归。

首次全量结果为210通过、1失败：旧MCP HTTP测试在工具发现阶段超时，发生于创建ToolRuntime之前。未改MCP源码、配置或断言；原参数单独复测该组5项通过，最终完整复跑 **211 passed, 37 warnings in 24.41s**。初次失败XML、SDK关闭流异常和后续通过结果分别保留，未确定唯一根因，不以复跑通过抹去失败。

服务初次健康探针也早于启动完成而连接被拒绝；等待同一新进程后健康200、未认证助手API403。原启动日志观测108.968秒，其中图导入约0.752秒、认证加载约27.348秒；没有改认证代码或据此断言唯一根因，不把启动墙时间当作研究节点性能。初次与最终检查分别留档。

日志I/O失败只累计handler.dropped_events，不改变业务结果；取消仍向上传播。测试使用替身资料/异常标记检查日志不含原文。日志关联和耗时真实执行，模型回复/usage用例是本地替身，未调用外部API。

## 3. 启用和复现

默认关闭，本地.env本轮未修改。需要在运行服务时记录，可在自己的.env中加入并重启：

```dotenv
RESEARCH_TRACE_ENABLED=true
RESEARCH_TRACE_DIR=.research_traces
```

目录只由进程环境指定，不接受请求中的日志路径。默认目录已被Git忽略，文件名为运行UUID。自动启用在模块加载时执行；修改环境后需重启。已有回调继续保留。

```powershell
# 不收费演示；默认临时目录，结束后清理。
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/run_trace_demo.py
# 保存演示证据，目录必须全新。
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/run_trace_demo.py --output-dir logs/trace-demo
# 查看一次真实研究的本地日志（将文件名替换成实际UUID）。
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/run_trace_demo.py --summary .research_traces/实际运行UUID.jsonl
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\DeepResearch-Agent-Runtime\Scripts\python.exe -m pytest tests/unit tests/integration tests/test_structured_output.py -q --disable-warnings
```

正式脚本也可直接在ainvoke的callbacks中附加ResearchTracer。Runtime补记需要父Runnable/图的回调上下文；单独脱离图调用工具时，没有完整根关联，不能据其零散SDK事件声称已追踪整次研究。

证据位于logs/observability-core：comparison-final、targeted.xml、regression.xml（首次失败）、mcp-isolated.xml、regression-final.xml、wheel/server检查及最终审计。日志仍不随代码提交。

## 4. 本轮边界

使用本地追加文件，无日志轮转/保留策略、跨进程聚合、费用计算、告警或远程面板。根中断或日志残缺时汇总可显示incomplete/invalid_lines，但不保证进程被强制终止时所有事件都落盘。I/O较慢会增加观测开销，没有进行性能优化宣称。

按当前学习目标，五个二开方向的核心版均具备实现和验证。接下来优先整体演示、中文讲解与项目材料，而不是继续增加可观测性基础设施。
