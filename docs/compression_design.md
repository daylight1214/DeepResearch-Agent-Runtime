# 研究压缩完整性与来源保留

## 现有问题与验收目标

正式研究对比每版 4 次中各有 3 次压缩 `finish_reason=length`。旧 `compress_research`
只要模型返回消息就把正文当作成功；其全面复述要求与有限输出预算容易发生冲突。
旧异常重试还会删去较早消息，可能使来源与事实一起消失；反复异常后返回普通错误字符串，
下游可能仍将其当作研究笔记。实验只证明这些现象，不证明调高预算即可提升研究质量。

本次最小目标是：截断或空正文不能成为成功笔记；有限预算内允许重新生成；成功后由代码
另附实际工具的 URL 清单。保留原有 Researcher/Supervisor 工作流，不建立完整 Context Manager。

## 调用契约

`runtime.context.compress_with_budget(factory, messages, initial_tokens=..., max_tokens=...,
source_urls=..., max_attempts=3)` 是异步函数。`factory(budget)` 返回带 `ainvoke(messages)`
的模型，调用节点负责模型名称、鉴权、RunnableConfig 和来源 artifact 的提取。
返回不可变 `CompressionResult(text, attempts, output_tokens_budget, source_urls)`。
`output_tokens_budget` 是最后一次允许输出的上限，不是实际 Token 使用量。

函数前置紧凑摘要系统要求：约 800 汉字为目标，合并重复内容，保留目标相关事实、限制、
不确定性与来源对应关系。该目标不是硬字数校验；调用方不应同时附加旧的“复述所有内容”
压缩系统提示。输入历史完整深拷贝，不按字符或消息顺序裁剪。

2026-12-13起，生产compress_research先通过runtime/context/manager.py将文本历史整理为只读证据并精确去重；原始历史保存在raw_notes。压缩策略位于runtime/context/strategies.py，旧顶层路径仍可兼容导入。辅助函数仍接受调用方准备的消息并深拷贝，不自行剪输入；非文本历史有兼容回退，详见compression_context.md和context_layout.md。

每次先判断结束原因，再检查正文：`finish_reason=length/max_tokens` 或
`stop_reason=max_tokens/length` 即使已有正文也属于不完整；只有 reasoning 块或空白同样失败。
失败后预算翻倍但不超过 `max_tokens`；达到预算上限或 `max_attempts` 就抛
`CompressionIncompleteError`。只重新生成完整正文，不把前次残缺输出拼接到下一轮。
异常提供 `reason/attempts/output_tokens_budget`，不保存原文；网络、鉴权、输入超限、取消等
其他异常直接传播，防止误判后重复请求。

2026-12-13新增：原生工具调用与纯DSML调用块也属于不合格输出，reason为tool_protocol。它按相同预算有限纠正，受max_attempts约束，即使当前预算已到上限也可纠正格式；不会为协议错误盲目增加输出空间。只有length/空白沿用原来的翻倍与预算上限规则。有解释的协议示例不会仅因包含调用块而被拒绝。

成功文本末尾附稳定去重的原始 URL 清单，其输入仅应来自实际工具 artifact，不能从模型
思考或未经工具验证的建议 URL 收集。无 URL 的本地工具研究合法。保留清单不代表每个
结论已被来源支持，也不认证网页官方身份，更不能用 URL 数量宣称研究质量提升。

## 离线验收

`$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'; .\DeepResearch-Agent-Runtime\Scripts\python.exe -m pytest tests/unit/test_compression.py -q --disable-warnings`

2026-12-12 实际执行：**16 passed in 0.50s**。首次误用系统 `python` 因 pytest 与
`_pytest` 来自不同安装位置而导入失败；改用项目既有解释器后通过，未更改全局依赖。

固定模型夹具覆盖：首次完整输出、不同提供方截断标记、翻倍后成功、预算夹到上限、次数先
耗尽、空白与 reasoning-only、来源不丢失、模型异常与取消传播、输入不就地修改、非法预算。
这些测试验证工程契约，不调用真实 API，不能代替真实研究的任务要求、引用与质量核对。

## 限制

完整的结束标记不能证明摘要没有遗漏、幻觉或错误引用。输入超过模型上下文窗口会直接失败，
本轮不使用静默删历史来“修复”。输出预算翻倍可能增加耗时与成本；天花板也可能不足。
来源清单保留完整 URL，但正文的逐条事实来源映射仍依赖模型，后续需独立证据核对。
