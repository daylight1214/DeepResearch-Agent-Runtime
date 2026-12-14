# Python asyncio cancellation shield 研究报告

## 核心语义

**Python asyncio cancellation shield**（`asyncio.shield`）用于“保护可等待对象不被取消”。当传入协程时，它会被自动调度为 Task。关键点：shield 保护的是**内部任务**，而非调用者——若包含 shield 的协程被取消，`something()` 中运行的任务不被取消，对内部协程而言视为取消未发生[1]。

## 调用者收到什么

调用者自身仍处于被取消状态，因此等待 shield 的 `await` 表达式仍会抛出 `CancelledError`（即便被保护任务继续运行）[1]。

## 被保护任务的取消状态

- 外部取消不会向内传播，内部任务继续运行。
- 若内部任务因其他方式（如自身被取消）而取消，“that would also cancel `shield()`”，即波及等待方[1]。
- 官方提醒应保存传入任务的引用，因为事件循环仅持弱引用，任务可能提前被回收[1]。

## CancelledError 处理

`asyncio.CancelledError` 自 3.8 起继承 `BaseException`（非 `Exception`），不会被 `except Exception` 误吞；文档强调“In almost all situations the exception must be re-raised”[2]。推荐模式：用 `try/except CancelledError` 执行清理后**重新 raise**，并可配合 `finally` 释放资源；shield 文档中捕获后赋值并继续的写法被明确标为 *not recommended*[1]。

## 限制

本轮素材未涵盖 `Task.cancelling()`、`Task.uncancel()`（3.11 新增）及 shield 返回类型定义，故不作断言。

### Sources

[1] asyncio-task.html（Shielding From Cancellation）: https://docs.python.org/3.11/library/asyncio-task.html
[2] asyncio-exceptions.html: https://docs.python.org/3.11/library/asyncio-exceptions.html