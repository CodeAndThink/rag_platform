"""One error format for every API. Codes are the contract; messages may change."""
import logging
from uuid import uuid4

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from app.groq import ModelUnavailable

ERRORS = {
    "BAD_REQUEST": (400, "Yêu cầu không đúng cú pháp."),
    "UNAUTHENTICATED": (401, "Vui lòng đăng nhập để tiếp tục."),
    "INVALID_CREDENTIALS": (401, "Sai thông tin đăng nhập hoặc tài khoản đang bị khóa."),
    "FORBIDDEN": (403, "Bạn không có quyền thực hiện thao tác này."),
    "RESOURCE_NOT_FOUND": (404, "Không tìm thấy nội dung yêu cầu."),
    "METHOD_NOT_ALLOWED": (405, "Phương thức không được hỗ trợ."),
    "DOCUMENT_PROCESSING": (409, "Tài liệu đang được xử lý, vui lòng thử lại sau."),
    "DOCUMENT_NOT_RETRYABLE": (409, "Chỉ xử lý lại được tài liệu đã thất bại và còn bản gốc."),
    "USERNAME_TAKEN": (409, "Tên đăng nhập đã tồn tại."),
    "LAST_ADMIN": (409, "Hệ thống cần ít nhất một Admin đang hoạt động."),
    "PUBLISH_CONFIRMATION_REQUIRED": (409, "Chuyển tài liệu sang public cần tạo yêu cầu rồi xác nhận."),
    "PUBLISH_CONFIRMATION_INVALID": (409, "Xác nhận chuyển sang public không hợp lệ, đã hết hạn hoặc đã dùng."),
    "DOCUMENT_ALREADY_PUBLIC": (409, "Tài liệu đã ở chế độ public."),
    "DELETE_CONFIRMATION_REQUIRED": (409, "Cần tạo yêu cầu xóa rồi xác nhận."),
    "DELETE_CONFIRMATION_INVALID": (409, "Xác nhận xóa không hợp lệ, đã hết hạn hoặc đã dùng."),
    "VISIBILITY_CONFLICT": (409, "Nội dung này đã tồn tại với chế độ hiển thị khác."),
    "QUESTION_TOO_LONG": (413, "Câu hỏi vượt giới hạn 512 token."),
    "UPLOAD_TOO_LARGE": (413, "Tệp vượt giới hạn 50 MiB."),
    "MODEL_INPUT_TOO_LARGE": (413, "Nội dung gửi tới mô hình quá lớn, vui lòng thu hẹp câu hỏi."),
    "UNSUPPORTED_MEDIA_TYPE": (415, "Chỉ hỗ trợ PDF, DOCX, MD và TXT."),
    "VALIDATION_ERROR": (422, "Dữ liệu gửi lên không hợp lệ."),
    "RATE_LIMITED": (429, "Yêu cầu đang vượt giới hạn, vui lòng thử lại sau."),
    "GUEST_LIMIT_REACHED": (429, "Hôm nay đã hết lượt hỏi cho khách. Vui lòng đăng nhập để hỏi tiếp."),
    "GUEST_ADDRESS_LIMIT_REACHED": (429, "Hôm nay mạng của bạn đã hết lượt hỏi cho khách. Vui lòng đăng nhập để hỏi tiếp."),
    "INTERNAL_ERROR": (500, "Hệ thống gặp lỗi, vui lòng thử lại sau."),
    "UPSTREAM_BAD_RESPONSE": (502, "Mô hình trả về kết quả không hợp lệ, vui lòng thử lại."),
    "UPSTREAM_ERROR": (502, "Dịch vụ mô hình gặp lỗi, vui lòng thử lại sau."),
    "MODEL_UNAVAILABLE": (503, "Mô hình tạm thời không sẵn sàng, vui lòng thử lại sau."),
    "MODEL_CAPACITY_EXCEEDED": (503, "Mô hình đang quá tải, vui lòng thử lại sau."),
    "MODEL_CONFIGURATION_ERROR": (503, "Mô hình chưa được cấu hình đúng, vui lòng báo quản trị viên."),
    "AUTH_NOT_CONFIGURED": (503, "Đăng nhập chưa được cấu hình, vui lòng báo quản trị viên."),
    "SERVICE_NOT_READY": (503, "Hệ thống chưa sẵn sàng, vui lòng thử lại sau."),
    "UPSTREAM_TIMEOUT": (504, "Hệ thống phản hồi quá lâu, vui lòng thử lại."),
}
HTTP_CODES = {400: "BAD_REQUEST", 404: "RESOURCE_NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}


class FieldError(BaseModel):
    field: str
    code: str
    message: str


class ErrorDetail(BaseModel):
    code: str
    message: str
    trace_id: str
    retry_after_seconds: int | None = None
    fields: list[FieldError] | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class ApiError(Exception):
    def __init__(self, code: str, message: str | None = None, *, retry_after_seconds: int | None = None,
                 fields: list[dict] | None = None, headers: dict | None = None):
        super().__init__(code)
        self.code = code
        self.status, default = ERRORS[code]
        self.message = message or default
        self.retry_after_seconds = retry_after_seconds
        self.fields = fields
        self.headers = dict(headers or {})
        if self.status == 401:
            self.headers.setdefault("WWW-Authenticate", "Bearer")
        if retry_after_seconds is not None:
            self.headers["Retry-After"] = str(retry_after_seconds)

    def body(self, trace_id: str) -> dict:
        return ErrorResponse(error=ErrorDetail(
            code=self.code, message=self.message, trace_id=trace_id,
            retry_after_seconds=self.retry_after_seconds, fields=self.fields)).model_dump(exclude_none=True)


class InvalidField(ValueError):
    """A value rejected by business rules. Reported like any other field error."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


def invalid(field: str, message: str) -> ApiError:
    return ApiError("VALIDATION_ERROR", fields=[{"field": field, "code": "invalid", "message": message}])


def to_api_error(exc: Exception) -> ApiError:
    """Translate any failure to a public error. Internal details never reach the message."""
    if isinstance(exc, ApiError):
        return exc
    if isinstance(exc, InvalidField):
        return invalid(exc.field, str(exc))
    if isinstance(exc, ModelUnavailable):
        return ApiError(exc.code, retry_after_seconds=exc.retry_after_seconds)
    if isinstance(exc, psycopg.errors.QueryCanceled):
        return ApiError("UPSTREAM_TIMEOUT")
    if isinstance(exc, psycopg.OperationalError):
        return ApiError("SERVICE_NOT_READY")
    if isinstance(exc, RequestValidationError):
        errors = exc.errors()
        if any(item["type"] == "json_invalid" for item in errors):
            return ApiError("BAD_REQUEST")
        # The rejected input is left out: it may contain passwords or private text.
        return ApiError("VALIDATION_ERROR", fields=[
            {"field": ".".join(str(part) for part in item["loc"][1:]) or str(item["loc"][0]),
             "code": item["type"], "message": item["msg"]} for item in errors])
    if isinstance(exc, HTTPException):
        error = ApiError(HTTP_CODES.get(exc.status_code, "BAD_REQUEST" if exc.status_code < 500 else "INTERNAL_ERROR"),
                         headers=exc.headers)
        error.status = exc.status_code
        return error
    return ApiError("INTERNAL_ERROR")


async def handle(request: Request, exc: Exception) -> JSONResponse:
    trace_id = getattr(request.state, "trace_id", None) or str(uuid4())
    error = to_api_error(exc)
    if error.status >= 500:
        logging.getLogger(__name__).error("Request failed code=%s cause=%s trace_id=%s",
                                          error.code, type(exc).__name__, trace_id)
    return JSONResponse(error.body(trace_id), error.status, headers={**error.headers, "X-Request-ID": trace_id})


def install(app: FastAPI) -> None:
    for kind in (ApiError, InvalidField, ModelUnavailable, psycopg.Error, RequestValidationError, HTTPException,
                 Exception):
        app.add_exception_handler(kind, handle)
