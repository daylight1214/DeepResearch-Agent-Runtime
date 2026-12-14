# Python asyncio cancellation shield：两类取消情形的比较

## 官方文档依据（本轮实际读取一次）
本轮调用 `official__read_asyncio_docs` 1 次，工具返回两个官方页面的节选（非全文）：[asyncio-task](https://docs.python.org/3.11/library/asyncio-task.html) 与 [asyncio-exceptions](https://docs.python.org/3.11/library/asyncio-exceptions.html) [1][2]。

## 情形(1)：调用者被取消
文档说明：`shield(aw)` 用于保护可等待对象；若包含它的协程被取消，运行 `something()` 的 Task **不被取消**，从 `something()` 视角取消“未发生”；但调用方仍被取消，故 `await` 表达式仍抛出 `CancelledError` [1]。

## 情形(2)：内部任务自身取消
文档说明：若 `something()` 由其他方式（即从其内部）被取消，“that would also cancel `shield()`” [1]。

## 如何等待仍在运行的任务
- 应等待传入 shield 的 **task 对象**；文档示例为 `task = asyncio.create_task(something()); await shield(task)`，并强调保存 task 引用（事件循环仅持弱引用）[1]。
- 文档给出忽略取消的写法 `try: res = await shield(task) except CancelledError: res = None`，但明确标注 **not recommended** [1]。
- `CancelledError` 可被捕获以执行自定义操作，但“in almost all situations the exception must be re-raised”；自 3.8 起为 `BaseException` 子类 [2]。

## 未明确/开放性问题
文档节选未明确：捕获后应如何具体等待该 task（如 `await task` 或 `asyncio.wait`）；等待是否仍可能再次被取消；情形(2) 下 shield 传播何异常；两页其余内容及 `Task.cancel()` 等章节未返回，不作推断 [1][2]。

### Sources
[1] asyncio-task: https://docs.python.org/3.11/library/asyncio-task.html
[2] asyncio-exceptions: https://docs.python.org/3.11/library/asyncio-exceptions.html