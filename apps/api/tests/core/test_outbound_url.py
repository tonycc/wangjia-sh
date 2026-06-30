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


def test_converts_dns_resolution_failure_to_domain_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_resolution(*args: object, **kwargs: object) -> list[object]:
        raise socket.gaierror("name resolution failed")

    monkeypatch.setattr(socket, "getaddrinfo", fail_resolution)

    with pytest.raises(UnsafeOutboundUrlError, match="域名无法解析"):
        validate_public_https_url("https://missing.example.com/v1")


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
