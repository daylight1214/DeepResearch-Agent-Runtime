# 显式来源约束与报告引用核对

本轮解决的问题是：模型可能在报告中引用未检索页面，检索返回的网页也可能不符合任务要求的来源域。单靠 prompt 无法形成可核对的保证。

实现位于 `src/open_deep_research/source_policy.py`，均为本地纯函数，不增加网络请求、RetrieverManager 或新的存储设施。调用方显式提供允许域，例如 `modelcontextprotocol.io`、`docs.python.org`。这些域由任务配置授权，并非系统自动识别所有官方来源。域名约束仅验证 host，不证明网站归属或页面事实正确。

## 调用顺序与接口

1. `validate_source_domains(domains: list[str]) -> list[str]`：配置入口校验显式 host，转小写 IDNA、去重。拒绝 scheme、端口、路径、userinfo、查询串、通配符、空字符串。错误为 `ValueError("invalid_source_domains")`，不回显配置原文。空列表表示不限域。
2. `is_allowed_source_url(url: str, domains: list[str]) -> bool`：仅允许合法 HTTP(S)，禁止 userinfo。匹配条件为 host 等于域名，或以 `.` 加域名结尾；`evildocs.python.org`、`docs.python.org.evil.test` 均不能冒充 `docs.python.org`。错误配置按拒绝处理。
3. `source_urls_from_messages(messages: list) -> list[str]`：只从成功 `ToolMessage` 的 `artifact['sources']` 中读取每项 `url`。没有该字段时，兼容旧 Tavily 的 `--- SOURCE n: title ---` 与下一行 `URL: ...`。不从 `AIMessage`、任意正文或内部 reasoning 搜集证据。存在空 sources 清单也不会回退正文，防止过滤后证据重新流入。
4. `canonical_source_url(url: str) -> str`：规范 host、默认端口并移除 fragment；保留 path/query/scheme 差异。非法地址返回空字符串。不同锚点不能充当不同页面；不推断重定向关系，也不任意移除追踪 query。它是保守的 URL 身份核对，不是网络去重器。
5. `report_source_check(report, source_urls, allowed_domains, min_citations=2) -> ReportSourceCheck`：解析报告中的 Markdown/普通 HTTP(S) URL，要求所有 URL 均在实际检索且允许域的清单中，并至少引用指定数量的不同 URL。报告中的所有 HTTP(S) URL 都按引用处理，正文中额外链接也受约束。

`ReportSourceCheck` 字段：`passed`、`error_codes`、`cited_urls`（规范去重后的报告 URL）、`available_urls`（实际检索且允许域）、`valid_cited_urls`（交集）和 `min_citations`。调用方可将 `available_urls` 作为有界修正提示的证据清单；修正次数及失败状态由工作流负责。本模块不自动重试。

固定错误码：`invalid_source_domains`、`invalid_citation_url`、`disallowed_citation_domain`、`unretrieved_citation`、`insufficient_citations`。非法含 userinfo URL 不会进入返回清单；异常不包含原始地址。

## 验收与限制

离线命令：`.\DeepResearch-Agent-Runtime\Scripts\python.exe -m pytest -q tests/unit/test_source_policy.py`，设置 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`。用例覆盖合法域、假域、userinfo、默认端口、IDNA、未检索页面、同页锚点、query 差异、成功工具 artifact、旧格式兼容与 AI 虚构来源拒绝。

2026-12-12 使用项目解释器实际执行上述命令，结果 **35 passed in 0.43s**。此前误用系统 Python 遇到用户 site 与 Anaconda 的 pytest 版本混用（`ImportError: cannot import name 'Dir'`）；已改用项目解释器，无需改动全局安装。

这些测试验证来源结构和可追溯关系，不验证网络真实可达、Tavily 行为、报告字数、事实正确性、引用是否支持对应结论或全局研究质量。工具 artifact 是集成层的可信边界，必须由真实检索结果构建；本模块不能独立证明任意第三方工具提供的 artifact 是真实结果。Markdown 提取支持常见行内链接与普通 URL，并非完整 Markdown 解析器。
