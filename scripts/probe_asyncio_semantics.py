"""用实际事件循环核对固定证据中的取消语义，不依赖模型或精确睡眠计时。"""

import argparse
import asyncio
import json
import platform
import sys
from pathlib import Path


async def probes():
    """通过事件门控制取消/清理顺序，避免把 Windows 调度延迟当成语义错误。"""
    if sys.version_info < (3, 11):
        raise RuntimeError("These Python 3.11 semantic probes require Python >=3.11")
    checks = {}
    current = asyncio.current_task()
    try:
        async with asyncio.timeout(0):
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                checks["timeout_cancels_current_task_at_deadline"] = asyncio.current_task() is current
                raise
    except TimeoutError:
        checks["timeout_error_caught_outside_context"] = True

    started, cancelled, release_cleanup, cleaned = [asyncio.Event() for _ in range(4)]
    async def worker():
        """被取消后等待测试明确允许清理结束，便于观察 wait_for 的等待语义。"""
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            await release_cleanup.wait()
            cleaned.set()
            raise

    target = asyncio.create_task(worker())
    waiter = None
    try:
        await started.wait()
        waiter = asyncio.create_task(asyncio.wait_for(target, 0))
        await cancelled.wait()
        checks["wait_for_cancel_requested_on_target"] = True
        checks["wait_for_waits_for_cleanup"] = not waiter.done() and not cleaned.is_set()
        release_cleanup.set()
        try:
            await waiter
        except TimeoutError:
            checks["wait_for_returns_after_target_cleanup"] = cleaned.is_set() and target.cancelled()
    finally:
        # 断言或外部取消也必须回收探针任务，不能污染下一轮事件循环。
        release_cleanup.set()
        for pending in [target, waiter]:
            if pending is not None and not pending.done():
                pending.cancel()
        await asyncio.gather(*[t for t in [target, waiter] if t is not None], return_exceptions=True)

    release_child = asyncio.Event()
    child = asyncio.create_task(release_child.wait())
    try:
        try:
            async with asyncio.timeout(0):
                await asyncio.shield(child)
        except TimeoutError:
            checks["shielded_child_survives_callers_timeout"] = not child.done() and not child.cancelled()
        release_child.set()
        checks["shielded_child_can_finish_later"] = await child
    finally:
        if not child.done():
            child.cancel()
        await asyncio.gather(child, return_exceptions=True)
    checks["asyncio_timeout_error_is_builtin_alias"] = asyncio.TimeoutError is TimeoutError
    checks["cancelled_error_is_base_exception_not_exception"] = (
        issubclass(asyncio.CancelledError, BaseException) and not issubclass(asyncio.CancelledError, Exception)
    )
    return {"python": platform.python_version(), "checks": checks,
            "passed": len(checks) == 9 and all(checks.values())}


def main():
    """独立保存真实探针结果，拒绝覆盖；外层超时防止错误实现无限等待。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("logs/context-baseline/semantics.json"))
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError("Existing evidence is preserved; choose a new output file")
    async def bounded():
        return await asyncio.wait_for(probes(), 5)
    result = asyncio.run(bounded())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result))
    if not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
