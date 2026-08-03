import pytest
from fastapi import HTTPException, status

from app.core.config import Settings
from app.core.security import (
    WECHAT_SUBJECT_SCOPE,
    create_session_token,
    get_current_user_id,
)
from app.domains.identity.jwt_utils import decode_access_token, encode_access_token


class TestSessionToken:
    def test_creates_signed_jwt_with_expiry_and_consumer_scope(self):
        token = create_session_token("user-123")
        claims = decode_access_token(token)
        assert claims["sub"] == "user-123"
        assert claims["subject_scope"] == WECHAT_SUBJECT_SCOPE
        assert claims["exp"] > claims["iat"]

    def test_extracts_user_id_from_valid_token(self):
        token = create_session_token("user-456")
        result = get_current_user_id(authorization=f"Bearer {token}")
        assert result == "user-456"

    def test_tokens_are_unique_per_login(self):
        assert create_session_token("user-789") != create_session_token("user-789")


class TestGetCurrentUser:
    def test_rejects_missing_authorization(self):
        with pytest.raises(HTTPException) as exc_info:
            get_current_user_id(authorization=None)
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED

    def test_rejects_wrong_scheme(self):
        with pytest.raises(HTTPException) as exc_info:
            get_current_user_id(authorization="Basic abc123")
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED

    def test_rejects_empty_bearer_token(self):
        with pytest.raises(HTTPException) as exc_info:
            get_current_user_id(authorization="Bearer ")
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED

    def test_rejects_non_jwt_token(self):
        with pytest.raises(HTTPException) as exc_info:
            get_current_user_id(authorization="Bearer some-random-token")
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED

    def test_rejects_legacy_plaintext_session_token(self):
        """回归: 旧格式 wechat-session:<user_id> 可被任何知道 user_id 的人伪造, 必须拒绝。"""
        with pytest.raises(HTTPException) as exc_info:
            get_current_user_id(authorization="Bearer wechat-session:user-123")
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED

    def test_rejects_expired_token(self):
        expired = create_session_token(
            "user-123", Settings(wechat_session_token_expire_minutes=-1)
        )
        with pytest.raises(HTTPException) as exc_info:
            get_current_user_id(authorization=f"Bearer {expired}")
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED

    def test_rejects_token_signed_with_other_secret(self):
        forged = create_session_token(
            "user-123", Settings(jwt_secret_key="attacker-forged-secret-at-least-32-bytes")
        )
        with pytest.raises(HTTPException) as exc_info:
            get_current_user_id(authorization=f"Bearer {forged}")
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED

    def test_rejects_identity_scope_token(self):
        """B 端 identity token(tenant/platform scope)不得当作 C 端会话使用。"""
        token = encode_access_token(
            subject_id="identity-user-1",
            tenant_id="tenant-1",
            membership_id="membership-1",
            session_id="session-1",
            client_id="admin-web",
            client_type="web",
            subject_scope="tenant",
            roles=[],
            permissions=[],
            permission_version=1,
        )
        with pytest.raises(HTTPException) as exc_info:
            get_current_user_id(authorization=f"Bearer {token}")
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
