import ipaddress
import socket
from urllib.parse import urlsplit


class UnsafeOutboundUrlError(ValueError):
    pass


def validate_public_https_url(url: str) -> str:
    normalized = url.strip().rstrip("/")
    parsed = urlsplit(normalized)
    if parsed.scheme != "https" or not parsed.hostname:
        raise UnsafeOutboundUrlError("请求地址必须是公网 HTTPS URL")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeOutboundUrlError("请求地址不能包含用户名或密码")
    if parsed.hostname.lower() == "localhost":
        raise UnsafeOutboundUrlError("请求地址不能使用 localhost")

    try:
        addresses = socket.getaddrinfo(
            parsed.hostname,
            parsed.port or 443,
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror as error:
        raise UnsafeOutboundUrlError("请求地址域名无法解析") from error

    for entry in addresses:
        address = ipaddress.ip_address(entry[4][0])
        if not address.is_global:
            raise UnsafeOutboundUrlError("请求地址不能解析到内网或保留地址")

    return normalized
