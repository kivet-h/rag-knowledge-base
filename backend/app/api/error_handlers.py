"""统一异常 -> HTTP响应转换"""

from app.core.exceptions import AppException
from app.core.logging import get_logger
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

logger = get_logger(__name__)


async def _app_exception_handler(_: Request, exc: AppException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.http_status, content={"code": exc.code, "message": exc.message}
    )


async def _unhandled_exception_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    logger.exception(
        "unhandled exception at %s %s", request.method, request.url.path
    )  # logger.exception：自动打印完整堆栈报错，记录请求方法 + 请求路径，方便后端排查
    # 对外统一返回 500 和固定错误信息，**不把原始异常堆栈暴露给前端**（安全）
    return JSONResponse(
        status_code=500,
        content={"code": "internal_error", "message": "服务内部错误"},
    )


# 把上面两个异常处理函数注册到 FastAPI 实例上。（`add_exception_handler`：FastAPI 注册全局异常处理器的接口）
# - 抛出 `AppException` 及其子类 → 走 `_app_exception_handler`
# - 其它所有没被捕获的异常（数据库报错、空指针等）→ 走兜底 `_unhandled_exception_handler`
def register_error_handlers(app: FastAPI) -> None:
    # AppException及其子类走业务处理器，返回对应的 HTTP 状态码和业务错误码，
    app.add_exception_handler(AppException, _app_exception_handler)  # type: ignore[arg-type]

    # 而其他未预期的异常走兜底处理器，记录完整堆栈并给前端返回通用的服务内部错误。
    app.add_exception_handler(Exception, _unhandled_exception_handler)
