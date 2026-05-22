import hashlib
import hmac


def mask_phone(phone: str) -> str:
    return f"{phone[:3]}****{phone[-4:]}" if len(phone) == 11 else phone


def hash_phone(phone: str, secret: str) -> str:
    return hmac.new(
        secret.encode("utf-8"),
        phone.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
