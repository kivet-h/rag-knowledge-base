"""FaseAPI 依赖项汇总"""

from typing import Annotated

from app.db.session import get_session
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

DbSession = Annotated[AsyncSession, Depends(get_session)]

# - `Annotated`：给类型附加额外元数据，这里附加 `Depends(get_session)`。
# - `DbSession` 是一个简写别名，等价于：`AsyncSession + 自动注入 get_session`。


# 不使用 DbSession
# from fastapi import Depends
# from sqlalchemy.ext.asyncio import AsyncSession
# @router.get("/users")
# async def list_users(session: AsyncSession = Depends(get_session)):


# 使用 DbSession
# @router.get("/users")
# async def list_users(session: DbSession):
# ...
