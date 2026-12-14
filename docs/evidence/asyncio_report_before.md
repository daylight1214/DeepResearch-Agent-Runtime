# Python 3.11 中 asyncio.wait_for 与 asyncio.timeout 对比说明

## 研究局限说明

本次检索仅实际获取到 Python 3.11 更新日志、GitHub asyncio Issue #253 及 asyncio.tasks 模块源码副本，未能取得 docs.python.org 3.11 版 asyncio-task 官方页面原文。以下凡官方文档未直接核实之处，均标注"文档未明确/未核实"，不作推测。

## 基本语义与调用方式

`wait_for(awaitable, timeout)` 为协程函数，直接 await 调用；`timeout()` 为异步上下文管理器（`async with`）。据 Issue #253 讨论，`wait_for` 超时时抛出 TimeoutError，但被包装的任务"尚未被取消"，取消发生在异常抛出之后 [2]。`timeout()` 取消的是当前任务而非目标对象，此点**官方文档未核实**。

## 异常类型

Issue #253 明确 `wait_for()` 抛出 `asyncio.TimeoutError` [2]。3.11 中 `asyncio.TimeoutError` 与内置 `TimeoutError` 的别名关系**文档未核实**。

## 取消行为

Issue #253 显示：`wait_for` 超时时先抛异常、后取消内部任务，`finally` 清理可能滞后一拍；Guido 指出任务"吸收取消并延迟返回"完全合法，故不能强制 `wait_for` 先取消再返回 [2]。屏蔽（shield）与取消抑制细节**文档未明确**。

## 3.11 新增与变化

`timeout()` 为 3.11 新增、`wait_for` 是否重实现**均未核实**。

## 迁移建议与兼容性

官方迁移建议**未获取**；可确证 `timeout()` 仅 3.11+ 可用（依"3.11 新增"性质），但该新增表述本身未被官方页面直接核实。

## 结论

现有证据仅能确认 `wait_for` 超时异常的"先抛后取消"时序特性 [2]；其余维度因官方文档未成功检索，须待补证，不宜下结论。

### Sources
[1] Changelog — Python 3.11 documentation: https://docs.python.org/3.11/whatsnew/changelog.html
[2] The documentation on task cancellation is unclear · Issue #253 · python/asyncio: https://github.com/python/asyncio/issues/253
[3] asyncio.tasks — PyData Theme documentation (asyncio/tasks.py source): https://pydata-sphinx-theme.readthedocs.io/en/v0.9.0/_modules/asyncio/tasks.html

---

**说明：** 上述正文约 380 字（不含引用链接），符合 500 字限制。但需坦诚指出：本次研究**未能检索到 Python 官方 3.11 asyncio 文档原文**，因此关于 `timeout()` 的取消作用域、3.11 重实现、异常别名统一、迁移建议等核心维度均无法据实引用，只能标注"未核实"。若需完整覆盖研究简报的六个维度，建议补充执行针对 `https://docs.python.org/3.11/library/asyncio-task.html` 与 `https://docs.python.org/3.11/whatsnew/3.11.html` 的定向检索后重写。