# 真实研究基线与故障记录

日期：2026-12-12。本次实际连接 DeepSeek 与 Tavily，验收的是研究链路、真实工具结果与来源可追溯性，不是研究质量评分。没有使用伪造搜索或固定模型回复冒充真实联网成功。

## 目标、标准与最终结果

主题：用中文解释 MCP 的 tools/list 工具发现与 tools/call 调用流程，正文不超过 800 个汉字，至少引用两个真实搜索来源。

最终通过记录：`logs/research-baseline/accepted/evidence.json`；生成报告：同目录 `report.md`。

| 验收项 | 实际证据 |
| --- | --- |
| 主图与研究子图执行 | write_research_brief、supervisor、researcher、researcher_tools、compress_research、final_report_generation 均观察到 |
| 真实搜索 | 工具回调记录 6 次 tavily_search 成功，每次返回 2 条来源 |
| 来源与引用 | 12 个不同搜索 URL，最终报告引用了其中 2 个，均为 MCP 官方项目来源 |
| 最终报告 | 597 个汉字；全文含 Markdown/URL 共 2138 字符；最终 finish_reason=stop |
| 运行时间 | 41.83 秒，仅表示该次运行，不是吞吐或延迟基准 |
| 可观测用量 | 回调记录 21 次模型调用，输入 67669、输出 14774 Token；不等于账单金额，也不包括此前失败尝试 |

原始证据中的 checks 全部为 true。引用核对检查的是“报告 URL 来自真实工具结果”，不代表已逐句审计报告全部观点。

## 发现的问题与实际修改

1. 首次 76.58 秒的运行完成了节点调度，却未得到有效报告；当时未采集模型结束元数据，不能断言唯一原因。DeepSeek 当前默认思考模式可能消耗有限输出预算，项目新增 `DEEPSEEK_THINKING_ENABLED` 明确控制，仅对 DeepSeek 传递 extra_body，其他提供方请求不变；最终报告节点遇到空正文会明确返回失败。
2. 一次后续运行在 266.37 秒退出超时；官方模型列表、极短请求及项目真实简述节点的独立诊断之后通过。该次超时原因没有充分证据判定，保留失败记录，不宣称网络问题已被代码彻底修复。
3. 一次 48.84 秒运行生成报告且观测到网页摘要调用，但初版验收器没有采集到工具结果，因此不能判定来源可追溯性通过。采集改为独立工具生命周期回调，避免依赖某一种图更新载荷形态。
4. 仅通过提示词要求少搜索不能形成硬性预算。新增可选 `SEARCH_MAX_QUERIES_PER_CALL` 与 `SEARCH_MAX_RESULTS_PER_QUERY`，执行前限制查询及结果数量，被截断的查询会在工具输出中明确披露。默认 None 保留上游行为；本地 .env 已选择 1 和 2。

前三次记录分别保留在 `logs/research-baseline/`、`verified/`、`final/`；最终通过记录单独存入 `accepted/`，没有覆盖失败记录。

## 复现与费用边界

```powershell
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/run_baseline.py --live --timeout 180 --output logs/research-baseline/recheck
```

必须显式提供 --live；该命令真实消耗模型和搜索用量。进程内限制为：1 个并发研究单元、2 个 Supervisor 研究轮次预算、3 个 Researcher 工具轮次、每次搜索 1 个查询且最多 2 条结果。一个模型轮次仍可能发起多个工具调用，因此这些设置不是全局请求数量或金额上限。

脚本仅记录模型结束原因、正文长度、工具名、Token 元数据及来源，不保存内部思考原文或凭据。超时与任一验收条件失败时，保留证据并返回非零退出码。

## 限制与下一步

最终报告未截断，但中间压缩节点触及输出上限（finish_reason=length）；引用和内容完整性不能由“流程通过”推导保证。后续 Context Manager 可针对预算与证据保留开展改造。本次还没有对多个主题重复测量，也没有证明研究质量、成功率或费用相对旧版有量化提升。

思考模式依据：[DeepSeek 官方 Thinking Mode 文档](https://api-docs.deepseek.com/guides/thinking_mode/)。API 文档是接入依据，具体效果仍以本机保存的真实验收证据为准。
