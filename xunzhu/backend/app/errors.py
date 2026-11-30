"""统一业务异常。"""
from __future__ import annotations


class AppError(Exception):
    def __init__(self, status_code: int, message: str, code: str | None = None):
        self.status_code = status_code
        self.message = message
        self.code = code or "app_error"
        super().__init__(message)


def bad_request(message: str, code: str = "bad_request") -> AppError:
    return AppError(400, message, code)


def unauthorized(message: str = "未登录或登录已失效", code: str = "unauthorized") -> AppError:
    return AppError(401, message, code)


def forbidden(message: str = "没有权限", code: str = "forbidden") -> AppError:
    return AppError(403, message, code)


def not_found(message: str = "资源不存在", code: str = "not_found") -> AppError:
    return AppError(404, message, code)


def conflict(message: str, code: str = "conflict") -> AppError:
    return AppError(409, message, code)


def too_many(message: str = "操作过于频繁，请稍后再试", code: str = "too_many_requests") -> AppError:
    return AppError(429, message, code)
