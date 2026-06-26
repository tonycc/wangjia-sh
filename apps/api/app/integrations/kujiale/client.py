import hashlib
from typing import Any


class KujialeApiError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message or f"酷家乐接口返回异常: {code}")


def build_kujiale_signature(
    *,
    app_secret: str,
    app_key: str,
    timestamp: int,
    appuid: str | None = None,
) -> str:
    raw = f"{app_secret}{app_key}{appuid or ''}{timestamp}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def parse_kujiale_response(payload: dict[str, Any]) -> Any:
    code = str(payload.get("c", ""))
    if code != "0":
        raise KujialeApiError(code=code, message=str(payload.get("m") or ""))
    return payload.get("d")
