"""离线输入预算估算：覆盖正文和请求结构，拒绝无法估算的非文本内容。

本首版以UTF-8字节数作为保守文本代理量，额外计入消息结构开销；
它不是DeepSeek精确tokenizer，不能保证服务端实际Token一定小于该数。
提供方最终usage仍是实际用量依据，不在此读取隐藏推理或远程请求。
"""

import json
from typing import Sequence

from langchain_core.messages import BaseMessage


class UnsupportedContextContentError(ValueError):
    """图像/音频等成本不能由文本字节推断，不能误报为已满足预算。"""


def estimate_input_tokens(messages: Sequence[BaseMessage]) -> int:
    """返回utf8_bytes_v1估算单位，包含角色/调用结构和固定消息框架余量。

文本块可计数，未知多模态块明确拒绝。artifact不作为模型正文发送，因此
不计入；来源若已投影到正文则自然计入。调用方须将系统指令一并传入。
"""
    total = 32
    for message in messages:
        content = message.content
        if isinstance(content, list):
            if any(not (isinstance(block, str) or (
                isinstance(block, dict) and block.get("type") == "text"
                and isinstance(block.get("text"), str)
            )) for block in content):
                raise UnsupportedContextContentError("Cannot estimate non-text context")
        elif not isinstance(content, str):
            raise UnsupportedContextContentError("Cannot estimate non-text context")
        # 不读取额外元数据/凭据，模型可见的调用结构和名称仍计入估算。
        payload = {"role": message.type, "content": content}
        for field in ("name", "tool_call_id", "tool_calls", "invalid_tool_calls"):
            value = getattr(message, field, None)
            if value:
                payload[field] = value
        # 兼容旧提供方保存在additional_kwargs里的原生调用结构；不读取reasoning。
        for field in ("tool_calls", "function_call"):
            if message.additional_kwargs.get(field):
                payload["raw_" + field] = message.additional_kwargs[field]
        total += len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 16
    return total
