import time
from urllib.parse import urlsplit

from app.core import storage_signing
from app.core.storage_signing import sign_storage_url, verify_storage_signature


def test_sign_and_verify_roundtrip():
    url = "http://example.com/storage/renders/scene.webp"
    signed = sign_storage_url(url, "secret-key", 3600)
    assert "sig=" in signed
    assert "exp=" in signed
    parts = urlsplit(signed)
    assert verify_storage_signature(parts.path, parts.query, "secret-key")


def test_reject_wrong_secret():
    url = "http://example.com/storage/renders/scene.webp"
    signed = sign_storage_url(url, "secret-key", 3600)
    parts = urlsplit(signed)
    assert not verify_storage_signature(parts.path, parts.query, "wrong-key")


def test_reject_expired(monkeypatch):
    url = "http://example.com/storage/file.png"
    signed = sign_storage_url(url, "key", 10)
    parts = urlsplit(signed)
    future = time.time() + 10 + 900 + 1

    class FakeTime:
        @staticmethod
        def time():
            return future

    monkeypatch.setattr(storage_signing, "time", FakeTime())
    assert not verify_storage_signature(parts.path, parts.query, "key")


def test_reject_missing_params():
    assert not verify_storage_signature("/storage/x", "", "key")
    assert not verify_storage_signature("/storage/x", "exp=9999999999", "key")
    assert not verify_storage_signature("/storage/x", "sig=abc", "key")


def test_url_is_stable_within_a_quarter_hour_and_never_expires_early(monkeypatch):
    def sign_at(now: float) -> str:
        monkeypatch.setattr(storage_signing.time, "time", lambda: now)
        return sign_storage_url("http://example.com/storage/a.webp", "key", 900)

    first = sign_at(900_000 + 1)
    assert sign_at(900_000 + 899) == first
    assert sign_at(900_000 + 901) != first
    assert "exp=901800" in first
