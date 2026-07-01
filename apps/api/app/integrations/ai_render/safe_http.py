import ipaddress
import socket
import ssl
from collections.abc import Callable, Iterable, Iterator
from types import TracebackType

import httpcore
import httpx

from app.core.outbound_url import UnsafeOutboundUrlError

Resolver = Callable[[str, int], list[str]]


def resolve_addresses(host: str, port: int) -> list[str]:
    try:
        results = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as error:
        raise UnsafeOutboundUrlError("请求地址域名无法解析") from error
    return [entry[4][0] for entry in results]


class SafeNetworkBackend(httpcore.NetworkBackend):
    """Resolve and pin a public IP at the actual TCP connection boundary."""

    def __init__(
        self,
        *,
        resolver: Resolver = resolve_addresses,
        connector: httpcore.NetworkBackend | None = None,
    ) -> None:
        self._resolver = resolver
        self._connector = connector or httpcore.SyncBackend()

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        addresses = self._resolver(host, port)
        if not addresses:
            raise UnsafeOutboundUrlError("请求地址域名未解析到任何 IP 地址")

        for value in addresses:
            try:
                address = ipaddress.ip_address(value)
            except ValueError as error:
                raise UnsafeOutboundUrlError("请求地址解析结果不是有效 IP 地址") from error
            if not address.is_global:
                raise UnsafeOutboundUrlError("请求地址不能解析到内网或保留地址")

        return self._connector.connect_tcp(
            addresses[0],
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        raise UnsafeOutboundUrlError("不允许使用 Unix socket 发起外部请求")


class _ResponseStream(httpx.SyncByteStream):
    def __init__(self, stream: Iterable[bytes]) -> None:
        self._stream = stream

    def __iter__(self) -> Iterator[bytes]:
        yield from self._stream

    def close(self) -> None:
        close = getattr(self._stream, "close", None)
        if close is not None:
            close()


class SafeHTTPTransport(httpx.BaseTransport):
    """HTTPX transport backed by an httpcore pool with a pinned-IP backend."""

    def __init__(self, *, network_backend: httpcore.NetworkBackend | None = None) -> None:
        self._pool = httpcore.ConnectionPool(
            ssl_context=ssl.create_default_context(),
            network_backend=network_backend or SafeNetworkBackend(),
        )

    def __enter__(self) -> "SafeHTTPTransport":
        self._pool.__enter__()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None = None,
        exc_value: BaseException | None = None,
        traceback: TracebackType | None = None,
    ) -> None:
        self._pool.__exit__(exc_type, exc_value, traceback)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self._pool.handle_request(
            httpcore.Request(
                method=request.method,
                url=httpcore.URL(
                    scheme=request.url.raw_scheme,
                    host=request.url.raw_host,
                    port=request.url.port,
                    target=request.url.raw_path,
                ),
                headers=request.headers.raw,
                content=request.stream,
                extensions=request.extensions,
            )
        )
        return httpx.Response(
            status_code=response.status,
            headers=response.headers,
            stream=_ResponseStream(response.stream),
            extensions=response.extensions,
        )

    def close(self) -> None:
        self._pool.close()


def build_safe_http_client(
    *, timeout_seconds: float, base_url: str = ""
) -> httpx.Client:
    return httpx.Client(
        base_url=base_url,
        transport=SafeHTTPTransport(),
        timeout=timeout_seconds,
        follow_redirects=False,
        trust_env=False,
    )
