import pytest

from app.integrations.kujiale.client import (
    KujialeApiError,
    build_kujiale_signature,
    parse_kujiale_response,
)


def test_build_kujiale_signature_without_appuid() -> None:
    assert build_kujiale_signature(
        app_secret="secret",
        app_key="appkey1234",
        timestamp=1485878400000,
    ) == "88a413d6685b55f14f3bc659ddd00001"


def test_build_kujiale_signature_with_appuid() -> None:
    assert build_kujiale_signature(
        app_secret="secret",
        app_key="appkey1234",
        timestamp=1485878400000,
        appuid="user42",
    ) == build_kujiale_signature(
        app_secret="secret",
        app_key="appkey1234",
        timestamp=1485878400000,
        appuid="user42",
    )
    # Verify appuid changes the signature
    assert build_kujiale_signature(
        app_secret="secret",
        app_key="appkey1234",
        timestamp=1485878400000,
        appuid="user42",
    ) != build_kujiale_signature(
        app_secret="secret",
        app_key="appkey1234",
        timestamp=1485878400000,
    )


def test_parse_kujiale_response_returns_d_on_success() -> None:
    assert parse_kujiale_response({"c": "0", "m": "", "d": {"ok": True}}) == {"ok": True}


def test_parse_kujiale_response_raises_on_business_error() -> None:
    with pytest.raises(KujialeApiError) as exc_info:
        parse_kujiale_response({"c": "-1", "m": "invalid", "d": None})
    assert exc_info.value.code == "-1"
    assert "invalid" in str(exc_info.value)
