"""FastAPI 应用入口"""

from app.api.error_handlers import register_error_handlers
from app.api.routes import chat, documents, health
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware


def create_app() -> FastAPI:
    configure_logging()
    logger = get_logger(__name__)

    # 配置日志
    app = FastAPI(title=settings.app_name)

    # 添加CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # 注册全局异常处理器
    register_error_handlers(app)

    # 挂载路由(统一带 /api 前缀)
    app.include_router(health.router, prefix="/api")
    app.include_router(documents.router, prefix="/api")
    app.include_router(chat.router, prefix="/api")

    logger.info("app initialized: %s", settings.app_name)

    return app


app = create_app()
