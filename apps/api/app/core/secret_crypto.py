from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


def _fernet() -> Fernet:
    key = get_settings().config_encryption_key
    if not key:
        raise RuntimeError(
            "AI_INTERIOR_CONFIG_ENCRYPTION_KEY is required to encrypt/decrypt config secrets"
        )
    return Fernet(key.encode())


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()


def is_encrypted(value: str) -> bool:
    try:
        _fernet().decrypt(value.encode())
        return True
    except InvalidToken:
        return False
