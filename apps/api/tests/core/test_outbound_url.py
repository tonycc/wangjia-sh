import socket

import pytest

from app.core.outbound_url import UnsafeOutboundUrlError, validate_public_https_url


@pytest.mark.parametrize(
    "url",
    [
        "http://api.example.com/v1",
        "https://localhost/v1",
        "https://127.0.0.1/v1",
        "https://user:pass@api.example.com/v1",
        "https:///v1",
    ],
)
def test_rejects_unsafe_urls(url: str) -> None:
    with pytest.raises(UnsafeOutboundUrlError):
        validate_public_https_url(url)


def test_rejects_hostname_resolving_to_private_ip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.8", 443))
        ],
    )

    with pytest.raises(UnsafeOutboundUrlError):
        validate_public_https_url("https://model.example.com/v1")


def test_rejects_hostname_when_any_resolved_ip_is_not_global(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.8", 443)),
        ],
    )

    with pytest.raises(UnsafeOutboundUrlError):
        validate_public_https_url("https://model.example.com/v1")


def test_allows_private_ip_when_flag_set(monkeypatch: pytest.MonkeyPatch) -> None:
    # 安全开关(env-only ai_model_allow_private_ips)打开时放行内网/保留 IP——供云内网 DNS
    # 把合法模型域名解析到内网 IP 的可信机器使用;默认仍拦(上面的测试)。
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.8", 443))
        ],
    )

    url = validate_public_https_url(
        "https://model.example.com/v1", allow_private_ips=True
    )
    assert url == "https://model.example.com/v1"


def test_converts_dns_resolution_failure_to_domain_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_resolution(*args: object, **kwargs: object) -> list[object]:
        raise socket.gaierror("name resolution failed")

    monkeypatch.setattr(socket, "getaddrinfo", fail_resolution)

    with pytest.raises(UnsafeOutboundUrlError, match="域名无法解析"):
        validate_public_https_url("https://missing.example.com/v1")


@pytest.mark.parametrize(
    "url",
    [
        "https://[::1/v1",
        "https://example.com:not-a-port/v1",
        "https://example.com:65536/v1",
    ],
)
def test_converts_malformed_url_to_domain_error(url: str) -> None:
    with pytest.raises(UnsafeOutboundUrlError, match="请求地址"):
        validate_public_https_url(url)


def test_rejects_explicit_zero_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )

    with pytest.raises(UnsafeOutboundUrlError, match="请求地址"):
        validate_public_https_url("https://example.com:0/v1")


def test_converts_dns_unicode_failure_to_domain_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_resolution(*args: object, **kwargs: object) -> list[object]:
        raise UnicodeError("invalid hostname")

    monkeypatch.setattr(socket, "getaddrinfo", fail_resolution)

    with pytest.raises(UnsafeOutboundUrlError, match="请求地址"):
        validate_public_https_url("https://invalid-hostname.example.com/v1")


def test_rejects_empty_dns_result(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [])

    with pytest.raises(UnsafeOutboundUrlError, match="请求地址"):
        validate_public_https_url("https://empty.example.com/v1")


def test_converts_unparseable_resolved_ip_to_domain_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("not-an-ip", 443))
        ],
    )

    with pytest.raises(UnsafeOutboundUrlError, match="请求地址"):
        validate_public_https_url("https://invalid-address.example.com/v1")


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://example.com/path?token=abc/",
            "https://example.com/path?token=abc/",
        ),
        (
            "https://example.com/path/?token=abc/#result/",
            "https://example.com/path?token=abc/#result/",
        ),
    ],
)
def test_only_removes_trailing_slash_from_path(
    monkeypatch: pytest.MonkeyPatch,
    url: str,
    expected: str,
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )

    assert validate_public_https_url(url) == expected


def test_accepts_public_ipv6(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (
                socket.AF_INET6,
                socket.SOCK_STREAM,
                6,
                "",
                ("2606:2800:220:1:248:1893:25c8:1946", 443, 0, 0),
            )
        ],
    )

    assert (
        validate_public_https_url("https://example.com/v1/")
        == "https://example.com/v1"
    )


def test_accepts_public_ipv6_literal(monkeypatch: pytest.MonkeyPatch) -> None:
    public_ipv6 = "2606:2800:220:1:248:1893:25c8:1946"

    def resolve(host: str, port: int, **kwargs: object) -> list[object]:
        assert (host, port) == (public_ipv6, 443)
        return [
            (
                socket.AF_INET6,
                socket.SOCK_STREAM,
                6,
                "",
                (public_ipv6, 443, 0, 0),
            )
        ]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)

    assert (
        validate_public_https_url(f"https://[{public_ipv6}]/v1/")
        == f"https://[{public_ipv6}]/v1"
    )


def test_rejects_loopback_ipv6_literal(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolve(host: str, port: int, **kwargs: object) -> list[object]:
        assert (host, port) == ("::1", 443)
        return [
            (
                socket.AF_INET6,
                socket.SOCK_STREAM,
                6,
                "",
                ("::1", 443, 0, 0),
            )
        ]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)

    with pytest.raises(UnsafeOutboundUrlError, match="请求地址"):
        validate_public_https_url("https://[::1]/v1")


def test_accepts_and_normalizes_public_https(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )

    assert (
        validate_public_https_url("  https://api.example.com/v1/  ")
        == "https://api.example.com/v1"
    )
