# Python 3.11 asyncio 超时与取消行为研究笔记

## 研究目标与证据范围

本笔记依据固定证据回答 Q1–Q8，仅覆盖 Python 3.11 的行为。证据来自两个官方页面：
- asyncio-task 文档：`https://docs.python.org/3.11/library/asyncio-task.html`（对应 K1–K4、K7、K8）
- asyncio-exceptions 文档：`https://docs.python.org/3.11/library/asyncio-exceptions.html`（对应 K5、K6）

## 核心结论（Q1–Q8）

**Q1 wait_for 超时取消谁。** `asyncio.wait_for` 超时会请求取消被等待的任务，并抛出 `TimeoutError`（K1）。

**Q2 wait_for 是否保证在指定秒数内返回。** 不保证。wait_for 会等待被等待对象实际完成取消，因此总等待时间可能超过设定的 timeout（K2）。

**Q3 timeout 何时取消谁。** `asyncio.timeout` 在截止时间到达时取消当前任务；并非等正常退出代码块后才取消另一个内部任务（K3）。

**Q4 timeout 转换后的超时异常在哪里捕获。** timeout 将自身超时引发的 `CancelledError` 转换为 `TimeoutError`，该 `TimeoutError` 应在上下文管理器外捕获（K4）。

**Q5 asyncio.TimeoutError 与内置 TimeoutError 的关系。** 在 Python 3.11 中，`asyncio.TimeoutError` 是内置 `TimeoutError` 的别名（K5）。

**Q6 CancelledError 的继承关系及清理原则。** `CancelledError` 自 Python 3.8 起继承 `BaseException`；取消时可清理资源，通常应重新抛出该异常（K6）。

**Q7 shield 保护内部任务后，调用者被取消会怎样。** shield 可使内部任务不被调用者的取消连带取消，但调用者执行 await 时仍会收到 `CancelledError`（K7）。

**Q8 timeout 加入标准库的版本。** `asyncio.timeout` 是 Python 3.11 新加入标准库的异步上下文管理器（K8）。

## 证据对应关系

| 问题 | 关键事实 | 来源 |
|---|---|---|
| Q1 | wait_for 超时取消被等待任务，抛 TimeoutError | K1 / asyncio-task |
| Q2 | 等待实际取消完成，总耗时可能超过 timeout | K2 / asyncio-task |
| Q3 | timeout 到点取消当前任务 | K3 / asyncio-task |
| Q4 | 转换为 TimeoutError，在上下文管理器外捕获 | K4 / asyncio-task |
| Q5 | asyncio.TimeoutError 是内置 TimeoutError 的别名 | K5 / asyncio-exceptions |
| Q6 | CancelledError 继承 BaseException，清理后通常重抛 | K6 / asyncio-exceptions |
| Q7 | shield 保护内部任务，但调用者 await 仍收到 CancelledError | K7 / asyncio-task |
| Q8 | asyncio.timeout 于 3.11 加入标准库 | K8 / asyncio-task |

## 限制与不确定性

1. 证据仅覆盖上述八点，未提供版本迁移细节、其他 API 行为或性能数据；笔记不补充版本历史或选型建议。
2. K6 中“自 Python 3.8 起继承 BaseException”是文档所述，本笔记未独立验证 3.8 之前的行为。
3. K2 的“可能超过设定 timeout”属文档明示的不保证性，未给出具体超出上限。
4. K4 的捕获位置为文档要求；未提供代码示例验证其他捕获方式的后果。
5. 所有结论仅适用于 Python 3.11；其他版本行为尚未验证。
6. 本批证据均来自官方文档，未包含运行时实验或第三方来源；工具证据与文档一致，但未做独立复现。

### 原始来源 URL（工具提供）
- https://docs.python.org/3.11/library/asyncio-task.html
- https://docs.python.org/3.11/library/asyncio-exceptions.html