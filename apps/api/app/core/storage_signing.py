import hashlib
import hmac
import time
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

# 到期时间向上取整到 15 分钟：同一时段内地址不变，浏览器和 nginx 才能命中缓存。
_EXPIRY_STEP_SECONDS = 900


def sign_storage_url(url: str, secret_key: str, expire_seconds: int) -> str:
    earliest = int(time.time()) + expire_seconds
    exp = -(-earliest // _EXPIRY_STEP_SECONDS) * _EXPIRY_STEP_SECONDS
    parts = urlsplit(url)
    qs = parse_qs(parts.query)
    qs["exp"] = [str(exp)]
    path_qs = urlencode(qs, doseq=True)
    sig = _compute_sig(f"{parts.path}?{path_qs}", secret_key)
    qs["sig"] = [sig]
    signed_query = urlencode(qs, doseq=True)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, signed_query, ""))


def verify_storage_signature(path: str, query_string: str, secret_key: str) -> bool:
    qs = parse_qs(query_string)
    sig_list = qs.get("sig")
    exp_list = qs.get("exp")
    if not sig_list or not exp_list:
        return False
    sig = sig_list[0]
    try:
        exp = int(exp_list[0])
    except ValueError:
        return False
    if time.time() > exp:
        return False
    without_sig = {k: v for k, v in qs.items() if k != "sig"}
    base = f"{path}?{urlencode(without_sig, doseq=True)}" if without_sig else path
    expected = _compute_sig(base, secret_key)
    return hmac.compare_digest(sig, expected)


def _compute_sig(payload: str, secret_key: str) -> str:
    return hmac.new(secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]
