import ipaddress
import socket
from urllib.parse import urlsplit, urlunsplit

from app.core.config import get_settings


class UnsafeOutboundUrlError(ValueError):
    pass


def validate_public_https_url(url: str, *, allow_private_ips: bool | None = None) -> str:
    if allow_private_ips is None:
        # 缺省读全局逃逸开关(AI_INTERIOR_AI_MODEL_ALLOW_PRIVATE_IPS,默认 False 严格),
        # 否则只有部分调用方传参,渲染适配器(liblib/ali/openai)的校验漏过豁免
        allow_private_ips = get_settings().ai_model_allow_private_ips
    try:
        parsed = urlsplit(url.strip())
        hostname = parsed.hostname
        parsed_port = parsed.port
    except ValueError as error:
        raise UnsafeOutboundUrlError("请求地址格式无效") from error

    port = 443 if parsed_port is None else parsed_port
    if not 1 <= port <= 65535:
        raise UnsafeOutboundUrlError("请求地址端口必须在 1 到 65535 之间")

    if parsed.scheme != "https" or not hostname:
        raise UnsafeOutboundUrlError("请求地址必须是公网 HTTPS URL")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeOutboundUrlError("请求地址不能包含用户名或密码")
    if hostname.lower() == "localhost":
        raise UnsafeOutboundUrlError("请求地址不能使用 localhost")

    try:
        addresses = socket.getaddrinfo(
            hostname,
            port,
            type=socket.SOCK_STREAM,
        )
    except (socket.gaierror, UnicodeError) as error:
        raise UnsafeOutboundUrlError("请求地址域名无法解析") from error

    if not addresses:
        raise UnsafeOutboundUrlError("请求地址域名未解析到任何 IP 地址")

    if not allow_private_ips:
        for entry in addresses:
            try:
                address = ipaddress.ip_address(entry[4][0])
            except ValueError as error:
                raise UnsafeOutboundUrlError("请求地址解析结果不是有效 IP 地址") from error
            if not address.is_global:
                raise UnsafeOutboundUrlError("请求地址不能解析到内网或保留地址")

    return urlunsplit(parsed._replace(path=parsed.path.rstrip("/")))
