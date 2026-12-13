"""消息与日期辅助：提取工具笔记、沿用超限回退裁剪、提供提示词日期。

仅处理既有消息，不执行工具，也不承担长期记忆管理。"""

from datetime import datetime
from langchain_core.messages import AIMessage, MessageLikeRepresentation, filter_messages


def get_notes_from_tool_calls(messages: list[MessageLikeRepresentation]):
    """从工具调用消息中提取笔记。"""
    return [tool_msg.content for tool_msg in filter_messages(messages, include_types="tool")]


def remove_up_to_last_ai_message(messages: list[MessageLikeRepresentation]) -> list[MessageLikeRepresentation]:
    """删除最后一条 AI 消息及其后的内容，以截断消息历史。

    通过移除近期上下文来处理 token 超限错误时，此函数很有用。

    Args:
        messages: 要截断的消息对象列表

    Returns:
        截断后的消息列表，保留最后一条 AI 消息之前的内容（不包含该消息）
    """
    # 从后向前遍历消息，查找最后一条 AI 消息
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], AIMessage):
            # 返回最后一条 AI 消息之前的所有内容（不包含该消息）
            return messages[:i]

    # 未找到 AI 消息，返回原始列表
    return messages


def get_today_str() -> str:
    """获取适合在提示和输出中显示的当前日期字符串。

    Returns:
        易读的日期字符串，格式如 'Mon Jan 15, 2024'
    """
    now = datetime.now()
    return f"{now:%a} {now:%b} {now.day}, {now:%Y}"
