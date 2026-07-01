import ssl

import httpcore
import httpx
import pytest

from app.core.outbound_url import UnsafeOutboundUrlError
from app.integrations.ai_render.safe_http import SafeHTTPTransport, SafeNetworkBackend


class RecordingStream(httpcore.NetworkStream):
    def __init__(self) -> None:
        self.server_hostname: str | None = None
        self.writes: list[bytes] = []
        self._response = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        response, self._response = self._response, b""
        return response

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self.writes.append(buffer)

    def close(self) -> None:
        return None

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        self.server_hostname = server_hostname
        return self

    def get_extra_info(self, info: str):
        if info == "is_readable":
            return False
        return None


class RecordingConnector(httpcore.NetworkBackend):
    def __init__(self) -> None:
        self.hosts: list[str] = []
        self.stream = RecordingStream()

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options=None,
    ) -> httpcore.NetworkStream:
        self.hosts.append(host)
        return self.stream

    def connect_unix_socket(self, path: str, timeout=None, socket_options=None):
        raise AssertionError("Unix sockets are not allowed")


class FailingConnector(RecordingConnector):
    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options=None,
    ) -> httpcore.NetworkStream:
        raise httpcore.ConnectError("connector failed")


def test_safe_backend_rejects_rebinding_to_private_ip_without_connecting() -> None:
    connector = RecordingConnector()
    backend = SafeNetworkBackend(
        resolver=lambda host, port: ["8.8.8.8", "10.0.0.7"],
        connector=connector,
    )

    with pytest.raises(UnsafeOutboundUrlError, match="内网或保留地址"):
        backend.connect_tcp("model.example", 443)

    assert connector.hosts == []


def test_safe_backend_connects_to_validated_ip_instead_of_hostname() -> None:
    connector = RecordingConnector()
    backend = SafeNetworkBackend(
        resolver=lambda host, port: ["8.8.8.8", "1.1.1.1"],
        connector=connector,
    )

    backend.connect_tcp("model.example", 443)

    assert connector.hosts == ["8.8.8.8"]


def test_httpcore_pool_preserves_host_header_and_tls_sni() -> None:
    connector = RecordingConnector()
    backend = SafeNetworkBackend(
        resolver=lambda host, port: ["8.8.8.8"],
        connector=connector,
    )
    pool = httpcore.ConnectionPool(network_backend=backend)

    response = pool.request("GET", "https://model.example/generation")

    assert response.status == 200
    assert response.content == b"ok"
    assert connector.hosts == ["8.8.8.8"]
    assert connector.stream.server_hostname == "model.example"
    assert b"Host: model.example" in b"".join(connector.stream.writes)


def test_safe_transport_maps_httpcore_connect_error_to_httpx_error() -> None:
    backend = SafeNetworkBackend(
        resolver=lambda host, port: ["8.8.8.8"],
        connector=FailingConnector(),
    )
    client = httpx.Client(transport=SafeHTTPTransport(network_backend=backend))

    with pytest.raises(httpx.ConnectError) as captured:
        client.get("https://model.example/generation")

    assert isinstance(captured.value.__cause__, httpcore.ConnectError)
