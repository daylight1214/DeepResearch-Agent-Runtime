"""按提供方构建请求选项，避免把 DeepSeek 专用参数传给其他模型。"""


def model_options(model_name: str, thinking_enabled: bool) -> dict:
    """显式控制 DeepSeek 思考模式；其他提供方保持原请求参数。"""
    if model_name.lower().startswith("deepseek:"):
        return {"extra_body": {"thinking": {"type": "enabled" if thinking_enabled else "disabled"}}}
    return {}
