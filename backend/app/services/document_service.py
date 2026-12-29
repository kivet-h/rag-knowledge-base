"""文档服务（对外暴露完整的业务能力：上传、列表、删除、重试、chunk 浏览）"""

# 受支持的 MIME 类型。Docling 还支持其他格式，本章先收敛为常见四种以便课件演示
import hashlib
from pathlib import PurePath
from uuid import UUID

from app.core.config import settings
from app.core.exceptions import NotFoundError, ValidationError
from app.core.logging import get_logger
from app.db.models import Document, DocumentChunk, DocumentStatus
from app.db.repositories.chunk_repo import ChunkStats, DocumentChunkRepository
from app.db.repositories.document_repo import DocumentRepository
from app.db.repositories.pipeline import ingest_document
from app.storage.file_service import FileService, get_file_service
from fastapi import BackgroundTasks, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

_ACCEPTED_MIME_TYPES: dict[str, str] = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "text/markdown": ".md",
    "text/x-markdown": ".md",
    "text/html": ".html",
    "application/xhtml+xml": ".html",
}

_ACCEPTED_SUFFIXES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".html": "text/html",
    ".htm": "text/html",
}


def _resolve_mime_and_suffix(file: UploadFile) -> tuple[str, str]:
    """根据 UploadFile 的扩展名和 content_type 共同判定。
    浏览器上传 .md 时常给 application/octet-stream，单靠 content_type 判断会误判，所以需要扩展名和 content_type 共同判定，且扩展名优先级更高。
    """
    suffix = PurePath(file.filename or "").suffix.lower()
    if suffix in _ACCEPTED_SUFFIXES:
        return _ACCEPTED_SUFFIXES[suffix], suffix

    mime = file.content_type or ""
    if mime in _ACCEPTED_MIME_TYPES:
        return mime, _ACCEPTED_MIME_TYPES[mime]

    raise ValidationError(
        f"不支持的文件类型：{file.filename}（{mime or '未知'}）。"
        "当前仅支持 PDF、DOCX、Markdown、HTML"
    )


# 删除接口的状态白名单
# 删除允许的状态：终态 + uploading（uploading 时后台任务还没真正写 chunks）
# parsing / indexing 状态时不允许删除，因为这时候 BackgroundTasks 正在写 chunks，避免跟删除竞争冲突。
_DELETABLE_STATUSES = frozenset(
    {DocumentStatus.READY, DocumentStatus.FAILED, DocumentStatus.UPLOADING}
)

logger = get_logger(__name__)


class DocumentService:
    """业务层：文档、chunks相关数据库操作

    注意：
    - 此文件主要是写业务代码，不直接写查询语句，CRUD 委托给 repo；但事务提交与刷新由本层负责
    - 操作数据库的文档，使用的是：backend/app/db/repositories/document_repo.py 文件封装提供的能力
    - 操作数据库的chunk，使用的是：backend/app/db/repositories/chunk_repo.py 文件封装提供的能力

    在哪使用：
    - 文档API路由文件（backend/app/api/routes/documents.py）

    主要功能：
    - upload：将文件上传至 COS 服务器
    - get: 根据 document_id 获取文档信息
    - list_documents: 获取文档列表
    - delete: 删除文档
    - retry: 从 failed 重新触发 ingest
    - list_chunks：获取某个文档的所有 chunk 列表
    - get_chunk：获取指定文档下某一条 chunk
    """

    def __init__(
        self, session: AsyncSession, file_service: FileService | None = None
    ) -> None:
        self.session = session
        self.repo = DocumentRepository(session)
        self.chunk_repo = DocumentChunkRepository(session)
        self.file_service = file_service or get_file_service()

    async def upload(
        self, file: UploadFile, background_tasks: BackgroundTasks
    ) -> Document:
        """将文件上传至 COS 服务器
        判断上传文档内容是否为空、是否超过上限 -->
        """
        mime_type, suffix = _resolve_mime_and_suffix(file)

        content = await file.read()
        max_bytes = settings.upload_max_size_mb * 1024 * 1024
        if len(content) == 0:
            raise ValidationError("上传文件为空")
        if len(content) > max_bytes:
            raise ValidationError(f"文件超过 {settings.upload_max_size_mb} MB 上限")

        file_hash = hashlib.sha256(content).hexdigest()
        existing = await self.repo.get_by_hash(file_hash)
        if existing is not None:
            # 命中幂等：直接复用现有记录，不重复入库
            logger.info("file_hash hit, reuse document: %s", existing.id)
            return existing

        object_key = await self.file_service.upload(
            content=content, file_hash=file_hash, suffix=suffix, mime_type=mime_type
        )

        document = Document(
            name=file.filename or f"{file_hash}{suffix}",
            file_hash=file_hash,
            mime_type=mime_type,
            size=len(content),
            storage_provider="cos",
            cos_bucket=self.file_service.bucket,
            cos_object_key=object_key,
            cos_region=self.file_service.region,
            status=DocumentStatus.UPLOADING,
        )

        await self.repo.add(document)
        # commit作用：真正把变更写进数据库。
        # 前面 await self.repo.add(document) 只是把对象加入 session 的待插入队列（pending 状态），并没有执行 SQL。
        # commit() 会先 flush（发出 INSERT 语句），再提交事务，之后其他连接或 session 才能查到这条记录。
        await self.session.commit()
        # refresh作用：提交之后，用 SELECT 把数据库中的最新值重新读取回 document 对象。之所以需要它，是因为这个模型有些字段由数据库生成，Python 对象里暂时没有值或者值已经过期。
        # 1. created_at、updated_at 使用了 server_default=func.now()，它们的值由 PostgreSQL 在插入时填充；refresh 会把这些值回填到对象上，从而避免调用方访问时触发懒加载并报错，也避免拿到 None。
        # 2. 它还会一并同步数据库里的触发器或默认值可能改动过的其他列，确保返回给接口层的 document 与数据库中一致。
        await self.session.refresh(document)

        # ingest_document 中使用的是独立的 session，所以进入后台任务之前，必须先 commit，保证 ingest pipeline 用独立 session 也能查到
        background_tasks.add_task(ingest_document, document.id)

        return document

    async def get(self, document_id: UUID) -> Document:
        """根据 document_id 获取文档信息"""
        doc = await self.repo.get_by_id(document_id)
        if doc is None:
            raise NotFoundError("文档不存在")

        return doc

    async def list_documents(
        self, page: int, page_size: int, *, status: DocumentStatus | None = None
    ) -> tuple[list[Document], int]:
        """获取文档列表"""
        return await self.repo.list_paginated(page, page_size, status=status)

    async def delete(self, document_id: UUID) -> None:
        """删除文档。
        DB 是真相之源：先删 DB 行再删 COS object，COS 删除失败仅打 warning，避免出现"DB 还在 / 用户以为删了"的更糟状态。
        ● 如果先删 COS 再删 DB，COS 删完后 DB 这一步报错，文档记录里指向的 object 就是"幽灵"
        ● 反过来，DB 删完即代表文档对用户消失，COS 即便残留也只是一个待清理的孤儿对象，用户体验更连贯
        """
        doc = await self.repo.get_by_id(document_id)

        if doc is None:
            raise NotFoundError("文档不存在")

        if doc.status not in _DELETABLE_STATUSES:
            raise ValidationError("文档处理中，请等待完成或失败后再删除")

        object_key = doc.cos_object_key
        await self.repo.delete(doc)
        await self.session.commit()

        await self.file_service.delete(object_key)
        logger.info("document deleted: id=%s", document_id)

    async def retry(
        self, document_id: UUID, background_tasks: BackgroundTasks
    ) -> Document:
        """从 failed 重新触发 ingest。"""
        doc = await self.repo.get_by_id(document_id)
        if doc is None:
            raise NotFoundError("文档不存在")
        if doc.status != DocumentStatus.FAILED:
            raise ValidationError("仅失败状态的文档支持重试")

        await self.chunk_repo.delete_by_document(document_id)
        doc.status = DocumentStatus.UPLOADING
        doc.error_message = None
        await self.session.commit()
        await self.session.refresh(doc)

        background_tasks.add_task(ingest_document, doc.id)
        logger.info("document retry scheduled: id=%s", document_id)
        return doc

    async def list_chunks(
        self, document_id: UUID, page: int, page_size: int
    ) -> tuple[list[DocumentChunk], int, ChunkStats | None]:
        """获取某个文档的所有 chunk 列表"""
        # 先确保 document 存在，否则空文档与"文档不存在"会混在一起
        await self.get(document_id)
        items, total = await self.chunk_repo.list_paginated_by_document(
            document_id, page, page_size
        )

        stats = await self.chunk_repo.get_stats(document_id)

        return items, total, stats

    async def get_chunk(self, document_id: UUID, chunk_id: UUID) -> DocumentChunk:
        """获取指定文档下某一条 chunk"""
        chunk = await self.chunk_repo.get_for_document(document_id, chunk_id)

        if chunk is None:
            raise NotFoundError("Chunk 不存在")

        return chunk
