import pytest
from fastapi import HTTPException, status

from app.core.security import create_session_token, get_current_user_id


class TestSessionToken:
    def test_creates_token_with_prefix(self):
        token = create_session_token("user-123")
        assert token.startswith("wechat-session:")
        assert "user-123" in token

    def test_extracts_user_id_from_valid_token(self):
        token = create_session_token("user-456")
        result = get_current_user_id(authorization=f"Bearer {token}")
        assert result == "user-456"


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

    def test_rejects_non_session_token(self):
        with pytest.raises(HTTPException) as exc_info:
            get_current_user_id(authorization="Bearer some-random-token")
        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
