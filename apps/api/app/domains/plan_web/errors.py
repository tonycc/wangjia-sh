from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute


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


class PlanWebRoute(APIRoute):
    """参数不合格时返回统一的错误正文；默认格式会把提交的内容原样带回。"""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError as error:
                raise api_error(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "INVALID_REQUEST",
                    "提交的内容不正确，请检查后重试",
                ) from error

        return handle
