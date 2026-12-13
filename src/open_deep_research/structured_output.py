"""在结构化结果交给图节点前校验，避免节点读取 None 的属性而崩溃。"""

import json
from typing import TypeVar

from langchain_core.exceptions import OutputParserException
from langchain_core.output_parsers.json import parse_json_markdown
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

SchemaT = TypeVar("SchemaT", bound=BaseModel)


def with_validated_structured_output(model, schema: type[SchemaT], *, max_attempts: int):
    """把模型调用和结果校验放入同一重试范围，返回符合 schema 的对象。

    有些提供方没有返回预期的工具调用，而是输出 JSON 文本。只有该文本能通过
    相同 Schema 校验时才接受；不读取 reasoning 内容，也不补造缺失字段。
    """
    def validate_response(result) -> SchemaT:
        """优先使用工具解析结果；必要时验证最终正文中的 JSON。"""
        try:
            parsed = result.get("parsed")
            if parsed is not None:
                # 已解析结果仍须符合当前 Schema，不能直接信任任意字典。
                return schema.model_validate(parsed)

            raw = result.get("raw")
            content = getattr(raw, "content", None)
            if isinstance(content, list):
                # 兼容文本块形式，只提取正文 text，不把其他块误当成最终答案。
                content = "\n".join(
                    block["text"] for block in content
                    if isinstance(block, dict)
                    and block.get("type") == "text"
                    and isinstance(block.get("text"), str)
                )
            if isinstance(content, str) and content.strip():
                return schema.model_validate(parse_json_markdown(content, parser=json.loads))
        except (ValueError, TypeError, AttributeError):
            # 验证异常可能包含原始输入，不把它直接放入日志或向用户回传。
            pass
        raise OutputParserException(
            f"模型未返回有效的 {schema.__name__} 结构化结果；请重试。"
        ) from None

    # 关键：校验器抛出的异常也位于 with_retry 内，空结果才会触发重新调用。
    return (
        model.with_structured_output(schema, include_raw=True)
        | RunnableLambda(validate_response)
    ).with_retry(stop_after_attempt=max_attempts)
