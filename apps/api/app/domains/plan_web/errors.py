from fastapi import HTTPException, status


def api_error(
    status_code: int, code: str, message: str, headers: dict[str, str] | None = None
) -> HTTPException:
    """message 可直接展示给用户。"""
    return HTTPException(
        status_code=status_code, detail={"code": code, "message": message}, headers=headers
    )


def service_unavailable() -> HTTPException:
    return api_error(
        status.HTTP_503_SERVICE_UNAVAILABLE, "SERVICE_UNAVAILABLE", "服务暂不可用，请稍后重试"
    )


def session_expired() -> HTTPException:
    return api_error(
        status.HTTP_401_UNAUTHORIZED, "SESSION_EXPIRED", "登录已过期，请重新登录"
    )
