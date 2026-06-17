import pytest

from app.core import secret_crypto


def test_encrypt_then_decrypt_roundtrips() -> None:
    token = secret_crypto.encrypt("sk-secret-123")
    assert token != "sk-secret-123"
    assert secret_crypto.decrypt(token) == "sk-secret-123"


def test_is_encrypted_true_for_ciphertext_false_for_plaintext() -> None:
    token = secret_crypto.encrypt("sk-secret-123")
    assert secret_crypto.is_encrypted(token) is True
    assert secret_crypto.is_encrypted("sk-plain") is False


def test_encrypt_without_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings

    monkeypatch.delenv("AI_INTERIOR_CONFIG_ENCRYPTION_KEY", raising=False)
    get_settings.cache_clear()
    with pytest.raises(RuntimeError):
        secret_crypto.encrypt("x")
    get_settings.cache_clear()


def test_decrypt_with_wrong_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    from cryptography.fernet import Fernet, InvalidToken

    from app.core.config import get_settings

    token = secret_crypto.encrypt("sk-secret-123")
    monkeypatch.setenv("AI_INTERIOR_CONFIG_ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    with pytest.raises(InvalidToken):
        secret_crypto.decrypt(token)
    get_settings.cache_clear()
