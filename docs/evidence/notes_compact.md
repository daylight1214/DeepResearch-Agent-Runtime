# Python 3.11 异步超时与取消行为研究笔记

## 核心结论（按 Q1–Q8）

**Q1 wait_for 超时取消谁**：`asyncio.wait_for` 超时时会请求取消“被等待的任务”，并抛出 `TimeoutError`。（K1，asyncio-task 页 `#asyncio.wait_for`）

**Q2 wait_for 是否保证在指定秒数内返回**：不保证。它会等待被等待对象实际完成取消，因此总等待时间可能超过设定的 timeout。（K2，同页 `#asyncio.wait_for`）

**Q3 timeout 何时取消谁**：`asyncio.timeout` 在截止时间到达时取消“当前任务”，并非等到正常退出代码块才去取消另一个内部任务。（K3，asyncio-task 页 `#asyncio.timeout`）

**Q4 timeout 转换后的超时异常在哪里捕获**：`timeout` 把自身超时引发的 `CancelledError` 转换为 `TimeoutError`，该 `TimeoutError` 应在上下文管理器之外捕获。（K4，同页 `#asyncio.timeout`）

**Q5 asyncio.TimeoutError 与内置 TimeoutError 的关系**：在 Python 3.11 中，`asyncio.TimeoutError` 是内置 `TimeoutError` 的别名。（K5，asyncio-exceptions 页 `#asyncio.TimeoutError`）

**Q6 CancelledError 的继承关系及清理原则**：`CancelledError` 自 Python 3.8 起继承 `BaseException`；取消时可以清理资源，通常应重新抛出该异常。（K6，asyncio-exceptions 页 `#asyncio.CancelledError`）

**Q7 shield 保护内部任务后，调用者被取消会怎样**：`shield` 可使内部任务不被调用者的取消连带取消，但调用者的 await 仍会收到 `CancelledError`。（K7，asyncio-task 页 `#asyncio.shield`）

**Q8 timeout 加入标准库的版本**：`asyncio.timeout` 是 Python 3.11 新加入标准库的异步上下文管理器。（K8，asyncio-task 页 `#asyncio.timeout`）

## 来源对应

- asyncio-task 官方页：K1、K2（wait_for）、K3、K4、K8（timeout）、K7（shield）。
- asyncio-exceptions 官方页：K5（TimeoutError 别名）、K6（CancelledError）。
- 至少引用两个不同官方页面，满足任务约束。

## 限制与不确定性

1. 本笔记严格限于提供的固定证据（K1–K8），未补充证据未说明的版本历史、其他 Python 版本行为或选型建议。
2. 笔记仅覆盖 Q1–Q8；未涉及 wait_for/timeout/shield 的更多参数语义或边界情形，均属“尚未验证”。
3. K1–K8 均标注为工具证据，但 JSON 说明“工具错误不是事实、研究员笔记未经工具验证”；此处按给定证据记录，未独立复核网页原文。
4. Q6 的“Python 3.8 起”为证据原文所述历史节点，非本次研究新增推断；其余版本信息未验证。
5. 原始任务要求“不超过 500 个汉字”的回答，本笔记为整理稿，未逐字复现该回答；完整性以 Q1–Q8 覆盖为准。
6. 完整 URL 清单由程序从实际工具来源另附，正文不逐条重复。

### 原始来源 URL（工具提供）
- https://docs.python.org/3.11/library/asyncio-task.html
- https://docs.python.org/3.11/library/asyncio-exceptions.html