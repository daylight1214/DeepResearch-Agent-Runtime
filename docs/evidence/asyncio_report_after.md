# Python 3.11 `asyncio.wait_for` 与 `asyncio.timeout` 对比

## 对比要点

**1. 参数形式**：`wait_for(aw, timeout)` 的 `timeout` 可为 `None`（无限等待）或秒数；`timeout(delay)` 是异步上下文管理器，`delay` 为 `None` 时同样不限时。

**2. 异常类型**：`wait_for` 超时抛出 `asyncio.TimeoutError`；`timeout` 上下文超时也抛出 `TimeoutError`。3.11 起 `asyncio.TimeoutError` 已是内置 `TimeoutError` 的别名（见 What's New）。

**3. 取消机制**：两者均通过向被等待任务注入取消实现超时，内部协程会被取消。`wait_for` 文档明确其会等待被取消的任务真正结束（"wait until the future is actually cancelled"）后才抛出超时异常；`timeout` 则在到期时取消当前任务并转换异常。

**4. 取消区分**：`timeout` 上下文中，外部取消引发的 `CancelledError` 不会被转为 `TimeoutError`，可据此区分超时与主动取消。`wait_for` 外部取消会传播 `CancelledError`。关于 3.11 取消计数（`uncancel()`/`cancelling()`）的细节，两页函数说明未明确展开，属"文档未明确说明"，仅见于 3.11 发布说明的取消相关章节。

**5. 嵌套与并发**：`timeout` 可嵌套，内层先到期者生效，便于组合多个 async 结构；`wait_for` 在并发场景需注意其会阻塞至取消完成，可能延迟返回。

**6. 迁移建议**：需精细区分取消来源、嵌套超时或组合异步结构时优先用 `timeout`；简单包裹单协程仍可用 `wait_for`。

## 来源

[1] asyncio Task 文档（含 wait_for/timeout）: https://docs.python.org/3/library/asyncio-task.html
[2] Python 3.11 What's New: https://docs.python.org/3/whatsnew/3.11.html
[3] asyncio 异常文档: https://docs.python.org/3.11/library/asyncio-exceptions.html