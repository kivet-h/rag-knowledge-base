"""入库流程整合：文档从解析-切分-chunk向量化-入向量数据库"""

from uuid import UUID

from app.core.logging import get_logger
from app.db.models import DocumentChunk, DocumentStatus
from app.db.repositories.chunk_repo import DocumentChunkRepository
from app.db.repositories.document_repo import DocumentRepository
from app.db.session import AsyncSessionLocal
from app.ingestion import embedder, parser, splitter
from app.storage.file_service import get_file_service

logger = get_logger(__name__)


async def _set_status(
    document_id: UUID, status: DocumentStatus, *, error_message: str | None = None
) -> None:
    async with AsyncSessionLocal() as session:
        repo = DocumentRepository(session)
        await repo.update_status(document_id, status, error_message=error_message)
        await session.commit()


async def ingest_document(document_id: UUID) -> None:
    """文档入库

    主要流程：
    DocumentRepository.get_by_id（获取cos_object_key、name）
    --> 设置状态为：parsing（Docling 解析中）
    --> 从 COS 获取文档二进制流，然后解析成markdown文档
    --> 设置状态为：indexing（切分 + 向量化 + 写 chunks 中）
    --> 将解析出来的 markdown 文档切分成 chunk
    --> 对切分后的 chunk 进行向量化
    --> 把切分好的 chunks 及其向量组装成 ORM 对象，批量写入 PostgreSQL 的 document_chunks 表，并提交事务。（DocumentChunkRepository.bulk_add）
    --> 设置状态为：ready（可被检索）

    如果except 捕获到了异常：设置状态为：failed
    """
    logger.info("ingest start: document_id=%s", document_id)

    try:
        # 从数据库获取已经上传成功了的文档
        async with AsyncSessionLocal() as session:
            doc_repo = DocumentRepository(session)
            document = await doc_repo.get_by_id(document_id)
            if document is None:
                logger.warning("document not found, slip ingest: %s", document_id)
                return
            object_key = document.cos_object_key
            filename = document.name

        # 从 COS 获取文档二进制流，然后解析成markdown文档
        await _set_status(document_id, DocumentStatus.PARSING)
        content = await get_file_service().download(object_key)
        documents = await parser.parse(filename, content)

        # 将解析出来的 markdown 文档切分成 chunk
        await _set_status(document_id, DocumentStatus.INDEXING)
        chunks = splitter.split(documents)
        if not chunks:
            raise ValueError("切分后没有任何 chunk，请检查文档内容")

        # 对切分后的 chunk 进行向量化
        # 向量化后的embeddings数据结构大致如下： [
        #     [0.0123, -0.0456, 0.0789, ..., 0.0011],   # 对应 chunks[0]，长度 1024
        #     [-0.0234, 0.0567, 0.0890, ..., -0.0022],  # 对应 chunks[1]，长度 1024
        # ]
        embeddings = await embedder.get_embeddings().aembed_documents(
            [c.page_content for c in chunks]
        )

        # 把切分好的 chunks 及其向量组装成 ORM 对象，批量写入 PostgreSQL 的 document_chunks 表，并提交事务。
        async with AsyncSessionLocal() as session:  # 1. 新开一个数据库会话
            chunk_repo = DocumentChunkRepository(session)  # 2. 构造仓储，绑定这个会话
            await chunk_repo.bulk_add(  # 3. 批量插入（内部 flush，未提交）
                [
                    DocumentChunk(
                        document_id=document_id,
                        content=c.page_content,
                        embedding=vec,
                        page_no=c.metadata.get("page_no"),
                        section_path=c.metadata.get("section_path"),
                        chunk_index=c.metadata["chunk_index"],
                        chunk_hash=c.metadata["chunk_hash"],
                        extra_metadata=c.metadata,
                    )
                    for c, vec in zip(chunks, embeddings, strict=True)
                    # strict=True：两个序列长度不等时直接抛 ValueError。因为向量和 chunk 必须一一对应，长度不一致说明上游出了问题，宁可报错也不能错位。
                ]
            )
            await session.commit()  # 4. 提交事务
        # 5. 退出 async with，会话自动关闭

        await _set_status(document_id, DocumentStatus.READY, error_message=None)
        logger.info("ingest done: document_id=%s, chunks=%d", document_id, len(chunks))

    except Exception as exc:
        logger.exception("ingest failed: document_id=%s", document_id)
        message = str(exc).strip() or exc.__class__.__name__
        await _set_status(
            document_id, DocumentStatus.FAILED, error_message=message[:500]
        )
