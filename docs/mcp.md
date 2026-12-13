# MCP Manager 首版

统一接入补充：原工具加载入口、旧配置兼容、基线修复与验收器回归合计 **72 项通过，0 失败/跳过**；其中 6 项真实本地 HTTP 场景。主服务已重启加载新配置。原始证据见 `logs/mcp-acceptance.xml` 与 `logs/mcp-demo.json`。真实研究基线另见 research_baseline.md。

原有 `utils.load_mcp_tools` 只连接一个 HTTP 服务，对 URL 强制追加 `/mcp`；发现异常返回空列表，调用者无法区分未配置和连接失败。本轮增加独立 Manager，并通过现有 BaseTool → ToolRuntime 边界接入，保留 Supervisor / Researcher 工作流。

## 配置与权限

新配置的每项服务均使用 `MCPServerConfig`：

```python
from open_deep_research.runtime.mcp import MCPManager, MCPServerConfig

servers = [MCPServerConfig(
    name="docs",
    url="http://127.0.0.1:8000/custom/mcp",
    tools=["search"],
    headers_from_env={"Authorization": "DOCS_MCP_AUTHORIZATION"},
)]
report = await MCPManager(servers, discovery_timeout=10).discover(
    existing_tool_names={"think_tool"},
)
```

- `url` 是完整 HTTP(S) endpoint，保持原样；不追加路径。为避免凭据进入 URL 日志，拒绝 userinfo、query、fragment。
- `tools` 是远端原名的显式白名单，默认 `[]`；空列表不会连接服务或授权任何工具。发现可见不等于允许执行。
- `headers_from_env` 的值是环境变量名，环境变量保存完整 header 值，例如完整的 `Bearer ...`。配置里不填明文 token；发现状态不保存变量值。
- `enabled=False` 在发出请求前禁用服务。重复服务名和非法超时在构造 Manager 时拒绝。
- 首版只支持 Streamable HTTP。未添加 stdio 子进程执行入口、连接池或自动重试。

旧 `mcp_config` 继续走原单服务兼容路径，保留历史 URL 根路径追加 `/mcp` 与工具名称语义。新多服务入口与兼容入口由 `utils.load_mcp_tools` 分流；迁移时请将 endpoint 和白名单改为上述显式配置。

## 调用链与生命周期

```text
get_all_tools → load_mcp_tools → MCPManager.discover
  → 每个服务独立 MultiServerMCPClient.get_tools(server_name=...)
  → SDK 临时 session：initialize → tools/list（含分页）→ DELETE / 关闭
  → 白名单过滤 → 浅复制工具并添加命名空间 → list[BaseTool]
researcher_tools → ToolRuntime → BaseTool.ainvoke
  → SDK 新 session：initialize → tools/call → DELETE / 关闭
```

实现基于实际安装的 `langchain-mcp-adapters 0.3.2` 与 `mcp 1.30.0`：adapters 的 `tools.load_mcp_tools(None, connection=...)` 在发现结束后关闭 session，返回的工具持有 connection 配置；调用时才重新创建 session。HTTP 客户端、transport、ClientSession 均由 SDK 的异步上下文管理，不把关闭后的 session 保存到 Manager。

工具本地名称为 `server__remote`；特殊字符或超过 64 字符时做归一化、截断并附加 SHA256 摘要。仍检查别名冲突，绝不覆盖现有工具。`adapter.adapt_tool` 浅复制 BaseTool 的 name 和 metadata，保留 SDK 协程闭包里的远端原名，并给协程增加取消边界。metadata 中的 `mcp_server`、`mcp_tool` 用于归属定位。

真实故障注入发现：本地慢工具被取消后，SDK 的 DELETE 与尚未完成的 POST 竞争，清理产生的 HTTP 500 异常组可能覆盖原取消，导致 Runtime 误报 `execution_error`。`adapter.await_sdk_call` 用独立任务承载 SDK 生命周期，外层通过 shield 接收取消，再取消并等待子任务清理，最后继续抛出原取消。发现和执行共用此边界；正常 SDK 异常仍正常传播。这样既保留 Runtime 的 `timeout` 分类，也不遗留后台清理任务。

本方案对有会话状态的远端工具有明确限制：发现与不同调用不共享 session。环境变量在每次 discover 时读取；已返回的工具使用该次发现的认证快照，凭据轮换后需要重新发现。远端副作用也不能通过取消本地协程撤销。

## 安全状态与失败边界

`MCPDiscoveryReport` 返回 `tools`、逐服务 `statuses` 和 `has_errors`。`MCPDiscoveryStatus` 含 `server_name`、`status`、`error_codes`、`available_count`、`selected_count`、`unknown_tools`、`conflicts`。`status` 为 `ready / partial / error / disabled / empty`。

| error_codes | 含义 |
| --- | --- |
| missing_env | 引用的环境变量缺失或为空，未建立连接 |
| timeout | 单服务发现超时 |
| unavailable | 初始化、传输、发现等普通异常 |
| unknown_tools | 白名单包含远端未发现的工具 |
| alias_conflict | 本地已有同名别名，拒绝覆盖 |

状态不包含 endpoint、headers、token 或原始异常。一个服务失败不影响随后服务；部分白名单有效时保留有效工具，同时报告错误。取消不转换成错误状态，继续向上抛出。执行失败和超时仍由既有 ToolRuntime 生成 `execution_error / timeout`，不把服务端错误文本送回模型。

SDK 默认 `terminate_on_close=True`，退出时尝试 DELETE 并关闭本地资源。服务不支持 DELETE、网络中断或远端忽略取消时，不能保证远端立即释放，需由远端服务自身的超时策略兜底。本轮测试证明的是本地 FastMCP 正常支持终止时的真实行为，不是所有外部服务的保证。

## 复现与验收

PowerShell 使用项目解释器：

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\DeepResearch-Agent-Runtime\Scripts\python.exe -m pytest tests/unit/test_mcp_manager.py tests/integration/test_mcp_http.py -q --disable-warnings
.\DeepResearch-Agent-Runtime\Scripts\python.exe scripts/run_mcp_demo.py
```

单元测试替换 SDK 客户端边界，覆盖多服务命名、白名单、闭包原名、元数据、缺失环境变量、未知工具、本地冲突、异常脱敏、发现超时及取消传播。

集成测试使用 SDK 自带 `FastMCP` 与 uvicorn，绑定 `127.0.0.1` 的系统分配端口，实际执行 HTTP 请求，不调用外部 API/LLM。观察 initialize 与 DELETE 次数，并检查测试服务的 session 实例表最终为空；私有实例表只用于测试观察，业务代码不依赖它。场景包括发现后重复调用、工具 `isError`、Runtime 超时、外部取消、不可用端口，以及发现阶段慢 tools/list 的超时与取消。失败及取消后再调用正常工具，证明返回的工具不会绑定已关闭 session。

2026-12-12 实际执行上述两组测试，结果为 **22 passed in 5.91s**（17 项单元、5 项真实 HTTP 集成）。本地演示实际输出 `ok=true`、`initializes=2`、`deletes=2`：一次发现、一次执行分别建立并关闭连接，结果保存于 `logs/mcp-demo.json`。这不代表已验收真实外部服务认证、OAuth 刷新或 LLM 使用 MCP 的研究质量。

本地服务 helper 会重建 sse-starlette 的进程级退出事件，以支持不同 `asyncio.run` 事件循环里的多轮服务测试；不替换 SDK HTTP transport。Windows 对不监听端口的连接可能在总预算到期前仍未完成拒绝，因此该场景接受明确 `unavailable` 或 `timeout`；另外使用活服务的错误 endpoint 确定性验证 HTTP 404 映射为 `unavailable`。

## 阅读顺序与本人二开边界

先读 `config.py` 的权限模型，再读 `manager.py` 的逐服务发现与安全状态，最后读 `adapter.py` 的别名及闭包保留，并运行本地演示。SDK 已提供 MCP 协议、分页、Schema 转换、结果转换及短连接资源管理；本人二开补充配置约束、白名单、命名隔离、局部故障隔离、安全发现报告与 Runtime 接入验收，没有重写协议实现。

官方版本参考：[adapters 源码](https://github.com/langchain-ai/langchain-mcp-adapters)、[MCP Python SDK v1.30.0](https://github.com/modelcontextprotocol/python-sdk/tree/v1.30.0)。当前 LangChain 最新文档已迁移到其他接口，本轮不升级到新 MCP API。
