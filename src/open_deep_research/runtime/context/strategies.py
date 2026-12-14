"""研究压缩策略：有界模型调用、输出完整性检查与来源 URL 保留。

本模块检查每次压缩请求的可选估算输入预算及输出完整性，不裁剪独有证据，
不实现检索、长期记忆或全节点Context Manager。调用节点负责模型配置和来源。
"""

from copy import deepcopy
from dataclasses import dataclass
import re
from typing import Callable, Protocol, Sequence

from langchain_core.messages import BaseMessage, SystemMessage
from .token_counter import estimate_input_tokens, UnsupportedContextContentError


class CompressionModel(Protocol):
    """允许真实 Runnable 和离线测试模型使用同一个最小调用接口。"""

    async def ainvoke(self, messages: list[BaseMessage]) -> BaseMessage:
        """接收完整研究历史，返回包含正文及结束原因的模型消息。"""
        ...


@dataclass(frozen=True)
class CompressionResult:
    """完整笔记及有限重试元数据；预算不是实际消费的 Token 数。"""

    text: str
    attempts: int
    output_tokens_budget: int
    source_urls: tuple[str, ...]
    estimated_input_tokens: int | None = None
    input_token_budget: int | None = None


class CompressionIncompleteError(RuntimeError):
    """输出始终为空或被截断；异常只携带诊断字段，不包含研究原文。"""

    def __init__(self, *, reason: str, attempts: int, output_tokens_budget: int):
        """保存调用次数和最后预算，供上游明确终止或记录失败。"""
        self.reason = reason
        self.attempts = attempts
        self.output_tokens_budget = output_tokens_budget
        super().__init__(
            f"Research compression incomplete: reason={reason}, "
            f"attempts={attempts}, output_tokens_budget={output_tokens_budget}"
        )


class CompressionInputBudgetError(CompressionIncompleteError):
    """模型调用前拒绝过大/不可估算输入；继承明确失败以穿过Supervisor旧兜底。"""

    def __init__(self, *, reason: str, estimate: int | None, budget: int,
                 attempts: int, output_tokens_budget: int):
        self.estimated_input_tokens = estimate
        self.input_token_budget = budget
        # 只携带计数/错误码，不输出任务、证据或提供方异常原文。
        super().__init__(reason=reason, attempts=attempts, output_tokens_budget=output_tokens_budget)


_COMPRESSION_INSTRUCTION = """将研究历史整理为紧凑、完整的研究笔记，正文目标约 800 汉字。
只保留与研究目标有关的事实、关键数据、来源对应关系、限制、冲突和不确定性。
合并重复信息，不复述大段网页原文或研究过程，不新增输入中不存在的事实。
保持事实与已知来源的可追溯关系；没有证据的内容标明尚未验证。
完整 URL 清单将由程序从实际工具来源另附，无须逐条重复该清单。
在预算内优先写完核心结论和必要限制，确保正文完整结束。"""


def _is_tool_protocol_output(response: BaseMessage, text: str) -> bool:
    """拒绝原生工具调用或纯DSML调用块；保留包含协议示例的正常解释正文。

    只识别明确的调用结构，不用工具名/关键词猜测事实质量；这不是通用语义验证器。
    """
    if (getattr(response, "tool_calls", None) or getattr(response, "invalid_tool_calls", None)
            or response.additional_kwargs.get("tool_calls") or response.additional_kwargs.get("function_call")):
        return True
    fenced = re.fullmatch(r"\s*```[^\n]*\n(.*?)\n?```\s*", text, re.DOTALL)
    body = fenced.group(1) if fenced else text
    calls = re.compile(r"<(?:｜|\|)+DSML(?:｜|\|)+\s+calls>.*?</(?:｜|\|)+DSML(?:｜|\|)+\s+calls>", re.DOTALL)
    remainder, count = calls.subn("", body)
    return bool(count) and not remainder.strip()


def _response_text(response: BaseMessage) -> str:
    """仅提取正文文本块，避免把 reasoning 或工具调用当作研究结论。"""
    content = response.content
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "\n".join(
            block["text"] for block in content
            if isinstance(block, dict) and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        ).strip()
    return ""


async def compress_with_budget(
    model_factory: Callable[[int], CompressionModel],
    messages: Sequence[BaseMessage],
    *,
    initial_tokens: int,
    max_tokens: int,
    source_urls: list[str],
    max_attempts: int = 3,
    input_token_budget: int | None = None,
) -> CompressionResult:
    """用有上限的输出预算生成笔记，失败时不把残缺输出交给报告节点。

    factory 每次接收当前输出预算并构建模型；空正文、length/max_tokens导致预算翻倍，
    工具协议输出以同预算有限纠正，最多max_attempts次且不超过max_tokens。
    网络、鉴权、输入超限和取消等其他异常原样传播，不删除历史掩盖失败。
    source_urls 应由调用方从真实工具 artifact 提取；本函数稳定去重并另附，
    不要求无搜索来源的本地研究一定有 URL，也不认证来源内容的真实性。
    input_token_budget为utf8_bytes_v1估算输入上限，与输出预算分别管理；None保留旧行为。
    """
    for name, value in (
        ("initial_tokens", initial_tokens), ("max_tokens", max_tokens),
        ("max_attempts", max_attempts),
    ):
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ValueError(f"{name} must be a positive integer")
    if initial_tokens > max_tokens:
        raise ValueError("initial_tokens must not exceed max_tokens")
    if input_token_budget is not None and (isinstance(input_token_budget, bool)
                                          or not isinstance(input_token_budget, int) or input_token_budget <= 0):
        raise ValueError("input_token_budget must be a positive integer or None")

    urls = tuple(dict.fromkeys(url.strip() for url in source_urls if url.strip()))
    budget = initial_tokens
    reason = "empty_text"
    for attempt in range(1, max_attempts + 1):
        estimate = None
        instruction = _COMPRESSION_INSTRUCTION
        if attempt > 1:
            # 新一轮重新生成完整摘要，绝不拼接上一轮的截断半句。
            instruction += (
                "\n上一次输出未完整完成（原因：" + reason +
                "）；请进一步合并重复内容，用更精练的正文完整表达核心事实。"
            )
            if reason == "tool_protocol":
                instruction += "\n上一轮返回了工具调用协议，不能交付。不要调用工具，直接整理已有证据。"
        # 深拷贝也保护消息对象；某些适配器可能在调用时调整其 metadata。
        invocation_messages = [SystemMessage(content=instruction), *deepcopy(list(messages))]
        if input_token_budget is not None:
            # 计入系统指令以及重试反馈；放在factory之前，超限时连模型配置都不创建。
            # 不删独有证据凑预算，原始状态和来源账本留给上游明确处理。
            try:
                estimate = estimate_input_tokens(invocation_messages)
            except UnsupportedContextContentError:
                raise CompressionInputBudgetError(
                    reason="unsupported_input_content", estimate=None, budget=input_token_budget,
                    attempts=attempt - 1, output_tokens_budget=budget,
                ) from None
            if estimate > input_token_budget:
                raise CompressionInputBudgetError(
                    reason="input_budget_exceeded", estimate=estimate, budget=input_token_budget,
                    attempts=attempt - 1, output_tokens_budget=budget,
                )
        response = await model_factory(budget).ainvoke(invocation_messages)
        metadata = response.response_metadata or {}
        # OpenAI/DeepSeek 常见 finish_reason，Anthropic 常见 stop_reason。
        truncated = any(
            str(metadata.get(key, "")).lower() in {"length", "max_tokens"}
            for key in ("finish_reason", "stop_reason")
        )
        text = _response_text(response)
        tool_protocol = _is_tool_protocol_output(response, text)
        if text and not truncated and not tool_protocol:
            if urls:
                text += "\n\n### 原始来源 URL（工具提供）\n" + "\n".join(
                    f"- {url}" for url in urls
                )
            return CompressionResult(text, attempt, budget, urls, estimate, input_token_budget)

        reason = "length" if truncated else "tool_protocol" if tool_protocol else "empty_text"
        # 协议错误不等于输出空间不足：保持预算，只按次数纠正；length/空白仍受预算天花板约束。
        if attempt == max_attempts or (reason != "tool_protocol" and budget >= max_tokens):
            raise CompressionIncompleteError(
                reason=reason, attempts=attempt, output_tokens_budget=budget,
            )
        if reason != "tool_protocol":
            budget = min(budget * 2, max_tokens)

    raise AssertionError("Validated attempt count must execute at least once")
