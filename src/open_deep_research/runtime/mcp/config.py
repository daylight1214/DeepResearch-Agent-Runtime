"""定义 MCP 服务的显式权限配置；凭据只在发现时从环境变量读取。"""

import re
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator


class MCPServerConfig(BaseModel):
    """描述一个 HTTP 服务；空 tools 表示不授权任何工具，url 是完整 endpoint。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")
    url: str = Field(repr=False)
    tools: list[str] = Field(default_factory=list)
    headers_from_env: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True

    @field_validator("url")
    @classmethod
    def validate_endpoint(cls, value: str) -> str:
        """验证而不请求 endpoint；拒绝容易在 URL 日志里泄露的内嵌凭据。"""
        try:
            parsed = urlsplit(value)
            valid = (
                parsed.scheme in {"http", "https"} and parsed.hostname
                and not parsed.username and not parsed.password
                and not parsed.query and not parsed.fragment
                and not any(character.isspace() for character in value)
            )
            # 访问 port 会检查非法端口，异常信息不包含配置原文。
            _ = parsed.port
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("MCP endpoint must be an HTTP(S) URL without credentials, query or fragment")
        return value

    @field_validator("tools")
    @classmethod
    def validate_tools(cls, values: list[str]) -> list[str]:
        """保留远端原名，去重但不扩大授权范围。"""
        if any(not value or not value.strip() for value in values):
            raise ValueError("MCP tool names must be nonempty")
        return list(dict.fromkeys(values))

    @field_validator("headers_from_env")
    @classmethod
    def validate_headers(cls, values: dict[str, str]) -> dict[str, str]:
        """只允许 HTTP header 名与环境变量名，避免将密钥误写进配置。"""
        for name, variable in values.items():
            if not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", name):
                raise ValueError("Invalid MCP header name")
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", variable):
                raise ValueError("MCP headers must reference environment variable names")
        return values
