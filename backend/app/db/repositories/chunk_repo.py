"""功能函数（插入、删除、获取 chunk）"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from app.db.models import Document, DocumentChunk
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload


@dataclass(frozen=True)
class ChunkStats:
    """单个文档下的 chunk 长度统计。
    全部 None 表示该文档当前没有任何 chunk（未入库 / 入库失败）。
    """

    total: int  # 这份文档一共切出几条 chunk（行数，不是字数）
    avg_length: int  # 平均每条多少字
    min_length: int  # 最短的一条多少字
    max_length: int  # 最长的一条多少字


class DocumentChunkRepository:
    """数据访问层：单个文档下的 chunk 操作

    作用：
    把对 文档 chunk 表（document_chunks）的一系列操作，封装成一个类，每个方法对应一个动作。

    注意：
    - DocumentChunkRepository 类自己不建数据库连接、不提交事务，只负责 “把 Python 对象和 SQL 语句互相翻译”。
    - 具体最终与数据库建立连接、提交事务的操作，是在使用此类的业务层中

    具体功能：
    - bulk_add：批量插入chunk（在参数中指定document_id）
    - delete_by_document：根据document_id，删除文档下所有chunk
    - list_paginated_by_document：根据 document_id 查询文档的 chunk 列表
    - get_for_document：查询某个文档下的某一条 chunk。按 document_id + chunk_id 双条件查询。
    - get_stats：获取单个文档下的 chunk 长度统计（文档chunk数/平均每条多少字/最短的一条多少字/最长的一条多少字）
    - vector_search：按 cosine 距离做 Top-K 向量检索。
    - keyword_search：中文关键字全文检索 Top-K：plainto_tsquery + ts_rank。
    """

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

    async def vector_search(
        self, query_embedding: list[float], top_k: int
    ) -> list[tuple[DocumentChunk, float]]:
        """按 cosine 距离做 Top-K 向量检索。

        - 仅检索状态为 ready 的文档（避免拿到尚未完成入库的脏 chunk）
        - 返回 (chunk, distance) 列表，distance 越小越相似（pgvector cosine_distance）
        - 用 selectinload 把所属 Document 一并加载，方便上层直接读 document.name
          而不会再发 N 次 lazy load 查询
        """

        distance = DocumentChunk.embedding.cosine_distance(query_embedding)

        stmt = (
            select(DocumentChunk, distance.label("distance"))
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(Document.status == "ready")
            .order_by(distance.asc())
            .limit(top_k)
            .options(selectinload(DocumentChunk.document))
        )

        rows = (await self.session.execute(stmt)).all()

        return [(chunk, float(dist)) for chunk, dist in rows]

    async def keyword_search(
        self, query: str, top_k: int
    ) -> list[tuple[DocumentChunk, float]]:
        """中文全文检索 Top-K：plainto_tsquery + ts_rank。

        - 用 chinese_zh 文本搜索配置（zhparser 切词，迁移里建好）
        - plainto_tsquery：自动把多个词 AND 起来，对用户输入容错最好
          （"差旅 报销"和"差旅报销"都会切成同一组 token）
        - 仅命中 status='ready' 文档，避免拿到尚未完成入库的脏 chunk
        - 返回 (chunk, ts_rank) 列表，ts_rank 越大越相关
        """
        tsquery = func.plainto_tsquery("chinese_zh", query)
        rank_expr = func.ts_rank(DocumentChunk.content_tsv, tsquery)
        stmt = (
            select(DocumentChunk, rank_expr.label("rank"))
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(
                Document.status == "ready",
                DocumentChunk.content_tsv.op("@@")(tsquery),
            )
            .order_by(rank_expr.desc())
            .limit(top_k)
            .options(selectinload(DocumentChunk.document))
        )
        rows = (await self.session.execute(stmt)).all()
        return [(chunk, float(rank)) for chunk, rank in rows]
