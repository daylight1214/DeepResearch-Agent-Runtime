"""来源约束的纯函数：连接检索 artifact、证据清单与最终报告引用。

这里只验证显式域名和实际检索 URL 的对应关系，不判断来源是否全球官方，
也不判断网页正文是否支持报告中的语义事实；联网与工作流重试由调用方负责。
"""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from langchain_core.messages import ToolMessage


def _host(value: str) -> str:
    """规范 DNS host；拒绝 URL 分隔符和宽松解析可能接受的非法标签。"""
    if not isinstance(value, str) or not value or any(c.isspace() for c in value):
        raise ValueError("invalid_source_domains")
    try:
        normalized = value.encode("idna").decode("ascii").lower().removesuffix(".")
    except UnicodeError:
        raise ValueError("invalid_source_domains") from None
    if len(normalized) > 253 or not all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
        for part in normalized.split(".")
    ):
        raise ValueError("invalid_source_domains")
    return normalized


def validate_source_domains(domains: list[str]) -> list[str]:
    """将显式 host 转成小写 IDNA 并去重；空列表表示不限制域名。

    scheme、端口、路径、userinfo、通配符和查询串均不是 host，必须显式拒绝。
    错误只返回稳定错误码，避免凭据或原始配置出现在异常文本中。
    """
    if not isinstance(domains, list):
        raise ValueError("invalid_source_domains")
    return list(dict.fromkeys(_host(domain) for domain in domains))


def canonical_source_url(url: str) -> str:
    """规范 HTTP(S) host/默认端口并移除 fragment；非法 URL 返回空字符串。

    保留 path 与 query，避免不同页面或不同查询被误判成同一证据。
    拒绝 userinfo、控制字符及反斜杠，防止解析器差异把伪造地址当成允许来源。
    """
    if not isinstance(url, str) or not url or any(c.isspace() for c in url) or "\\" in url:
        return ""
    try:
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()
        if scheme not in {"http", "https"} or parsed.username is not None or parsed.password is not None:
            return ""
        hostname = _host(parsed.hostname or "")
        port = parsed.port
        # 空端口不属于可复用的规范地址；不能静默改成无端口 URL。
        if parsed.netloc.endswith(":"):
            return ""
        netloc = hostname
        if port is not None and (scheme, port) not in {("http", 80), ("https", 443)}:
            netloc += f":{port}"
        return urlunsplit((scheme, netloc, parsed.path, parsed.query, ""))
    except (ValueError, UnicodeError):
        return ""


def is_allowed_source_url(url: str, domains: list[str]) -> bool:
    """检查合法 HTTP(S) URL 是否落在配置域或其子域；错误配置按拒绝处理。"""
    canonical = canonical_source_url(url)
    if not canonical:
        return False
    try:
        normalized = validate_source_domains(domains)
    except ValueError:
        return False
    hostname = urlsplit(canonical).hostname
    return not normalized or any(
        hostname == domain or hostname.endswith("." + domain)
        for domain in normalized
    )


def source_urls_from_messages(messages: list) -> list[str]:
    """仅从成功 ToolMessage 提取证据，绝不信任 AIMessage 的自述 URL。

    新工具以 artifact['sources'] 为准（即使清单为空也不回退）。兼容工具只读取
    明确的 SOURCE 标题和下一行 URL；支持字符串和MCP文本块，不扫描普通正文或reasoning。
    """
    urls = []
    for message in messages:
        if not isinstance(message, ToolMessage) or message.status != "success":
            continue
        artifact = message.artifact
        if isinstance(artifact, dict) and "sources" in artifact:
            sources = artifact["sources"]
            candidates = [item.get("url") for item in sources if isinstance(item, dict)] if isinstance(sources, list) else []
        else:
            content = message.content
            if isinstance(content, list):
                # MCP SDK通常保留文本块列表；仅展开文字，忽略图像/资源等其他载荷。
                # 仍要求明确的SOURCE协议，不能将模型猜测或任意正文URL升级成证据。
                content = "\n".join(
                    block if isinstance(block, str) else block["text"]
                    for block in content
                    if isinstance(block, str) or (isinstance(block, dict) and block.get("type") == "text"
                                                 and isinstance(block.get("text"), str))
                )
            if not isinstance(content, str):
                continue
            candidates = re.findall(
                r"^--- SOURCE \d+: [^\r\n]* ---\r?\nURL: (https?://[^\s]+)\s*$",
                content, flags=re.MULTILINE,
            )
        for candidate in candidates:
            canonical = canonical_source_url(candidate)
            if canonical and canonical not in urls:
                urls.append(canonical)
    return urls


def _report_urls(report: str) -> list[str]:
    """读取 Markdown/普通 HTTP URL；去除句末标点和 Markdown 的闭合括号。"""
    urls = []
    for candidate in re.findall(r"https?://[^\s<>\[\]`\"']+", report, flags=re.IGNORECASE):
        candidate = candidate.rstrip(".,;!，。；！")
        # URL 内部平衡的括号属于路径；只有多出的右括号属于 Markdown 语法。
        while candidate.endswith(")") and candidate.count(")") > candidate.count("("):
            candidate = candidate[:-1]
        if candidate not in urls:
            urls.append(candidate)
    return urls


@dataclass(frozen=True)
class ReportSourceCheck:
    """结构化校验结果；URL 清单用于有界修正，错误码可安全进入状态与日志。"""

    passed: bool
    error_codes: list[str]
    cited_urls: list[str]
    available_urls: list[str]
    valid_cited_urls: list[str]
    min_citations: int


def report_source_check(
    report: str, source_urls: list[str], allowed_domains: list[str], min_citations: int = 2,
) -> ReportSourceCheck:
    """验证每条报告 URL 均已检索且域允许，并达到不同页面的最低数量。

    同一 URL 的不同 fragment 只计一次。路径、query、scheme 的差异保留，
    不擅自假定重定向关系；引用是否合法不代表事实或论证正确。
    """
    errors = []
    try:
        domains = validate_source_domains(allowed_domains)
    except ValueError:
        return ReportSourceCheck(False, ["invalid_source_domains"], [], [], [], min_citations)
    available = list(dict.fromkeys(
        canonical_source_url(url) for url in source_urls if is_allowed_source_url(url, domains)
    ))
    cited = []
    valid = []
    for raw in _report_urls(report):
        canonical = canonical_source_url(raw)
        if not canonical:
            errors.append("invalid_citation_url")
            continue
        if canonical not in cited:
            cited.append(canonical)
        if not is_allowed_source_url(canonical, domains):
            errors.append("disallowed_citation_domain")
        elif canonical not in available:
            errors.append("unretrieved_citation")
        elif canonical not in valid:
            valid.append(canonical)
    if len(valid) < min_citations:
        errors.append("insufficient_citations")
    errors = list(dict.fromkeys(errors))
    return ReportSourceCheck(not errors, errors, cited, available, valid, min_citations)
