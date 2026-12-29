from uuid import UUID

from app.db.models import Document, DocumentStatus
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


class DocumentRepository:
    """数据访问层：文档操作

    作用：
    把对文档表（documents）的一系列操作，封装成一个类，每个方法对应一个动作。

    注意：
    - DocumentRepository 类自己不建数据库连接、不提交事务，只负责 “把 Python 对象和 SQL 语句互相翻译”。
    - 具体最终与数据库建立连接、提交事务的操作，是在使用此类的业务层中

    具体功能：
    - get_by_id：根据 document_id 从数据库获取指定文档
    - get_by_hash：根据 文档hash(file_hash) 从数据库获取指定文档
    - add：向数据库中添加文档
    - update_status: 根据 document_id 更新数据库中指定文档的文档状态
    - list_paginated：分页获取文档列表
    - delete：删除文档。由数据库外键 ON DELETE CASCADE 级联删除（Document.chunks 配了 delete-orphan）
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, document_id: UUID) -> Document | None:
        """根据 document_id 从数据库获取指定文档"""
        return await self.session.get(Document, document_id)

    async def get_by_hash(self, file_hash: str) -> Document | None:
        """根据 文档hash(file_hash) 从数据库获取指定文档"""
        stmt = select(Document).where(Document.file_hash == file_hash)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def add(self, document: Document) -> Document:
        """向数据库中添加文档"""
        self.session.add(document)
        await self.session.flush()
        return document

    async def update_status(
        self,
        document_id: UUID,
        status: DocumentStatus,
        *,
        error_message: str | None = None,
    ) -> None:
        """根据 document_id 更新数据库中指定文档的文档状态"""
        doc = await self.get_by_id(document_id)
        if doc is None:
            return
        doc.status = status

        if error_message is not None or status != DocumentStatus.FAILED:
            doc.error_message = error_message

    async def list_paginated(
        self, page: int, page_size: int, *, status: DocumentStatus | None = None
    ) -> tuple[list[Document], int]:
        """分页获取文档列表"""
        offset = (page - 1) * page_size
        items_stmt = (
            select(Document)
            .order_by(Document.created_at.desc())
            .offset(offset)
            .limit(page_size)
        )
        count_stmt = select(func.count()).select_from(Document)

        if status is not None:
            items_stmt = items_stmt.where(Document.status == status)
            count_stmt = count_stmt.where(Document.status == status)

        items = (await self.session.execute(items_stmt)).scalars().all()
        total = (await self.session.execute(count_stmt)).scalar_one()

        return list(items), int(total)

    async def delete(self, document: Document) -> None:
        """删除文档。由数据库外键 ON DELETE CASCADE 级联删除（Document.chunks 配了 delete-orphan）。"""
        await self.session.delete(document)
