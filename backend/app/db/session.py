"""异步数据库 engine / session 工厂"""

from collections.abc import AsyncIterator

from app.core.config import settings
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

# 创建异步数据库引擎：负责和数据库建立连接、管理连接池
engine: AsyncEngine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_pre_ping=True,  # 每次取连接前做心跳检测，避免拿到已断开的连接
)

# 会话工厂：用来批量生成 AsyncSession
AsyncSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,  # 表示执行commit()之后，不要把ORM对象里的字段标记为过期
    autoflush=False,
)


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI依赖：提供请求级AsyncSession"""
    async with AsyncSessionLocal() as session:
        yield session


# 分段解释：
# 1. **`create_async_engine`**
# 异步引擎，维护连接池，和 MySQL / Postgres / SQLite 异步驱动通信。
#    - `echo=False`：不打印生成的 SQL（开发可以改成 True 看日志）
#    - `pool_pre_ping=True`：连接取出前校验是否存活，规避数据库断开的坑。

# 2. **`async_sessionmaker`**
# 会话工厂，专门产出异步会话 `AsyncSession`。
#    - `expire_on_commit=False`：commit 提交后，对象字段还能直接访问，不用再去数据库查；
#    - `autoflush=False`：不会在查询前自动刷新 pending 的变更，由你自己控制什么时候 flush。

# 3. **`get_session` 生成器函数**
# 这是 FastAPI 的依赖函数。
#    - 每进来一个 HTTP 请求，执行 `async with` 新建一个独立会话；
#    - `yield session`：把会话交给接口函数使用；
#    - 请求结束后，`async with` 自动关闭、归还连接到连接池。

# >
# > 数据流：请求进来 → 调用 `get_session` → 拿到 `AsyncSession` → 接口执行增删改查 → 请求结束自动回收会话。
