"""健康检查接口：验证后端、数据库、COS 连通性"""

from typing import Literal

from app.core.config import settings
from app.core.logging import get_logger
from app.db.deps import DbSession
from app.storage.cos_client import get_cos_client
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

logger = get_logger(__name__)

router = APIRouter(prefix="/health", tags=["health"])

HealthStatusValue = Literal["ok", "error", "not_configured"]


class HealthStatus(BaseModel):
    status: HealthStatusValue
    detail: str | None = None


# 返回 ok 即代表后端进程正常
@router.get("", response_model=HealthStatus, operation_id="healthApp")
async def health() -> HealthStatus:
    return HealthStatus(status="ok")


# 执行一个最简单的语句 SELECT 1 验证数据库连通性
@router.get("/db", response_model=HealthStatus, operation_id="healthDb")
async def health_db(session: DbSession) -> HealthStatus:
    try:
        result = await session.execute(text("SELECT 1"))
        result.scalar_one()
        return HealthStatus(status="ok")
    except Exception as exc:
        logger.exception("db health check failed")
        return HealthStatus(status="error", detail=str(exc))


@router.get("/cos", response_model=HealthStatus, operation_id="healthCos")
async def health_cos() -> HealthStatus:
    if not settings.cos_configured:
        return HealthStatus(status="not_configured", detail="COS 凭据未在 .env 中配置")

    try:
        ok = await get_cos_client().ping()
    except Exception as exc:
        logger.exception("cos health check failed")
        return HealthStatus(status="error", detail=str(exc))

    return (
        HealthStatus(status="ok")
        if ok
        else HealthStatus(status="error", detail="head_bucket 失败")
    )
