"""工作流领域错误：统一携带业务错误码与 HTTP 状态。"""


class WorkflowError(Exception):
    status_code = 400

    def __init__(self, code: str, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        if status_code is not None:
            self.status_code = status_code


def bad_request(code: str, message: str) -> WorkflowError:
    return WorkflowError(code, message, status_code=400)


def forbidden(code: str, message: str) -> WorkflowError:
    return WorkflowError(code, message, status_code=403)


def not_found(code: str, message: str) -> WorkflowError:
    return WorkflowError(code, message, status_code=404)


def conflict(code: str, message: str) -> WorkflowError:
    return WorkflowError(code, message, status_code=409)


def unavailable(code: str, message: str) -> WorkflowError:
    return WorkflowError(code, message, status_code=503)
