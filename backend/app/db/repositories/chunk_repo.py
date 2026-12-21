"""功能函数（插入、删除、获取 chunk）"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from app.db.models import DocumentChunk
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class ChunkStats:
    """单个文档下的 chunk 长度统计。
    全部 None 表示该文档当前没有任何 chunk（未入库 / 入库失败）。
    """

    total: int  # 这份文档一共切出**几条** chunk（行数，不是字数）
    avg_length: int  # 平均每条多少字
    min_length: int  # 最短的一条多少字
    max_length: int  # 最长的一条多少字


class DocumentChunkRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def bulk_add(self, chunks: Sequence[DocumentChunk]) -> None:
        """批量插入chunk"""
        if not chunks:
            return
        self.session.add_all(chunks)
        await self.session.flush()

    async def delete_by_document(self, document_id: UUID) -> None:
        """根据document_id，删除文档下所有chunk"""
        stmt = delete(DocumentChunk).where(DocumentChunk.document_id == document_id)
        await self.session.execute(stmt)

    async def list_paginated_by_document(
        self, document_id: UUID, page: int, page_size: int
    ) -> tuple[list[DocumentChunk], int]:
        """根据 document_id 查询文档的 chunk 列表
        必须按 document_id 过滤——chunk 是全表存一张，不筛就把别的文档的 chunk 也捞出来了
        """
        offset = (page - 1) * page_size
        items_stmt = (
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .order_by(DocumentChunk.chunk_index.asc())
            .offset(offset)
            .limit(page_size)
        )
        count_stmt = (
            select(func.count())
            .select_from(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
        )

        items = (await self.session.execute(items_stmt)).scalars().all()
        total = (await self.session.execute(count_stmt)).scalar_one()

        return list(items), int(total)

    async def get_for_document(
        self, document_id: UUID, chunk_id: UUID
    ) -> DocumentChunk | None:
        """查询某个文档下的某一条 chunk。按 document_id + chunk_id 双条件查询。
        强校验归属，避免拿 A 文档的 id 越权读 B 文档的 chunk。
        """
        stmt = select(DocumentChunk).where(
            DocumentChunk.id == chunk_id, DocumentChunk.document_id == document_id
        )

        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_stats(self, document_id: UUID) -> ChunkStats | None:
        """获取单个文档下的 chunk 长度统计"""
        length = func.char_length(DocumentChunk.content)
        stmt = select(
            func.count().label("total"),
            func.avg(length).label("avg_len"),
            func.min(length).label("min_len"),
            func.max(length).label("max_len"),
        ).where(DocumentChunk.document_id == document_id)

        row = (await self.session.execute(stmt)).one()

        if not row.total:
            return None

        return ChunkStats(
            total=int(row.total),
            avg_length=int(row.avg_len or 0),
            min_length=int(row.min_len or 0),
            max_length=int(row.max_len or 0),
        )
