# 整体演示：约8分钟讲清项目

## 1. 一句话说明（30秒）

“我基于Open Deep Research保留多Agent研究工作流，补充了统一工具运行时、HTTP MCP管理、压缩上下文、跨研究记忆和本地安全追踪，并用分层实验验证效果。”

不要说从零写了LangGraph、MCP协议或研究模型。

![五模块在研究循环中的接入点](assets/runtime-overview.svg)

先沿蓝色主线讲原有研究流程，再指向绿色模块讲本人补充的边界；记忆和追踪为可选能力。

## 2. 跑五模块串联（2分钟，无需密钥）

先安装依赖，然后在仓库根目录执行：

```powershell
python scripts/run_project_demo.py --output-dir logs/project-demo-new
```

目录需全新。观察checks全部为true，任务A记忆命中0、任务B为1，MCP initialize/DELETE均10。打开结果中的一份trace，用下列命令查看其汇总：

```powershell
python scripts/run_trace_demo.py --summary logs/project-demo-new/traces/实际UUID.jsonl
```

讲清楚：主图、HTTP、工具、数据库、日志都实际执行，模型回复固定。演示中的“2+1=3”用来验证模块协同，不是深度研究质量指标。普通运行不带--output-dir会使用临时目录并清理。

## 3. 展示可恢复错误（1分钟）

```powershell
python scripts/run_demo.py
python scripts/run_trace_demo.py
```

正常工具可用、未知工具与参数错误分类；真实Researcher子图在未知工具后继续完成。追踪示例根状态ok，但Runtime错误仍有unknown_tool，说明“执行返回”和“中间没有错误”不是同一回事。

## 4. 展示研究质量证据（2分钟）

![受测改善与额外成本](assets/evaluation-evidence.svg)

打开[整体评价](project_review.md)与[历史报告前](evidence/asyncio_report_before.md)/[后](evidence/asyncio_report_after.md)，说明：

- 来源检查核对实际检索页面和授权域，不是仅判断链接是否长得像官网。
- 来源/篇幅/压缩完整性的改善有真实样本支持，样本每组4次。
- 固定重复资料的旧笔记曾只输出协议，新处理保留八项事实；助手复核不等于独立质量评分。
- 更严格交付增加了调用与耗时，不宣传全面提速省钱。

可展示[紧凑笔记样例](evidence/notes_compact.md)与固定八项事实夹具`tests/fixtures/context_baseline/asyncio_311.json`，按“取消谁、何处捕获”等条件逐项核对，而非只看文风。

## 5. 指向源码（2分钟）

按这条主线阅读即可，不需要现场讲完所有类：

```text
deep_researcher.researcher_tools → ToolRuntime → executor/registry → ToolMessage
compress_research → context.manager/strategies → 独立source_urls
write_research_brief / final_report_generation → Memory读写
框架回调 / Runtime最终结果 → ResearchTracer → summarize_trace
```

说明SDK提供了什么、本人补了什么；指出默认关闭的可选功能、词面记忆检索和估算预算的限制。

需要解释失败处理时，打开[关键失败对比图](assets/failure-boundary.svg)，说明关键研究失败停止下游，工具错误仍可恢复，可选记忆故障仍降级；不将“报告返回”当成唯一成功标准。

## 真实研究演示（另行可选，会产生费用）

最终收尾已实际运行真实双任务，结果与内容限制见[最终验收](final_acceptance.md)。如需要演示五模块的真实业务闭环，可按该文档运行`run_live_acceptance.py --live`；它使用白名单官方资料，不调用Tavily，不能代替开放主题检索。以下保留原Tavily研究入口，二者不混成同一组质量实验。

按README配置四个模型、Tavily及密钥，选择与主题对应的域约束。直接编译图验收入口：

```powershell
python scripts/run_baseline.py --live --output logs/live-showcase-new --timeout 240
```

等待生成report.md和evidence.json，检查节点、真实搜索来源、引用及报告结束情况。此脚本包含自己的研究规模限制，不是浏览器或五模块全开验收。普通Studio界面还涉及langgraph.json保留的认证；没有有效身份时403不等于模型错误。

本轮没有新增付费真实研究；使用的是历史真实证据与新跑的免费串联演示。不要把它们剪辑成同一次实时实验。
