from unittest.mock import MagicMock

from app.core import token_blocklist
from app.core.security import create_session_token, get_current_user_id
from app.core.token_blocklist import is_token_revoked, revoke_token
from app.domains.identity.jwt_utils import decode_access_token


def test_revoke_and_check(monkeypatch):
    mock_redis = MagicMock()
    store = {}

    def setex(key, ttl, value):
        store[key] = value

    def exists(key):
        return 1 if key in store else 0

    mock_redis.setex = setex
    mock_redis.exists = exists
    monkeypatch.setattr(token_blocklist, "_redis_client", mock_redis)

    assert not is_token_revoked("session-abc")
    revoke_token("session-abc", 3600)
    assert is_token_revoked("session-abc")


def test_revoked_token_rejected(monkeypatch):
    mock_redis = MagicMock()
    revoked = set()

    mock_redis.setex = lambda k, t, v: revoked.add(k)
    mock_redis.exists = lambda k: 1 if k in revoked else 0
    monkeypatch.setattr(token_blocklist, "_redis_client", mock_redis)

    token = create_session_token("user-revoke-test")
    claims = decode_access_token(token)
    session_id = claims["session_id"]

    assert get_current_user_id(authorization=f"Bearer {token}") == "user-revoke-test"

    revoke_token(session_id, 3600)

    import pytest
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc_info:
        get_current_user_id(authorization=f"Bearer {token}")
    assert exc_info.value.status_code == 401


def test_redis_failure_allows_request(monkeypatch):
    mock_redis = MagicMock()
    mock_redis.exists.side_effect = ConnectionError("redis down")
    monkeypatch.setattr(token_blocklist, "_redis_client", mock_redis)

    assert not is_token_revoked("any-session")
