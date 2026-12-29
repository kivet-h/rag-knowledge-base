"""文档API路由

API列表：
- 文档操作：
    - post /documents：将文件上传至 COS 服务器
    - get /documents：获取文档列表
    - get /documents/{document_id}：根据 document_id 获取文档信息
    - delete /documents/{document_id}：根据 document_id 删除文档信息
    - post /documents/{document_id}/retry：重新触发 ingest
- 文件下载和预览:
    - get /documents/{document_id}/file：返回文档原始字节
- chunk操作：
    - get /documents/{document_id}/chunks：获取某个文档的所有 chunk 列表
    - get /documents/{document_id}/chunks/{chunk_id}：获取指定文档下某一条 chunk
"""

from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from app.api.schemas.documents import (
    DocumentChunkDetail,
    DocumentChunkListResponse,
    DocumentChunkRead,
    DocumentChunkStats,
    DocumentListResponse,
    DocumentRead,
    DocumentStatusValue,
)
from app.db.deps import DbSession
from app.db.models import DocumentStatus
from app.services.document_service import DocumentService
from fastapi import APIRouter, BackgroundTasks, File, Query, Response, UploadFile

# - **`prefix`**：这个文件里所有路径自动加前缀。所以下面写 `@router.get("")` 实际是 `GET /documents`，写 `"/{document_id}"` 实际是 `GET /documents/{document_id}`。
# - **`tags`**：只影响 Swagger UI（`/docs`）里的分组标题，方便前端 / 测试按模块折叠。
router = APIRouter(prefix="/documents", tags=["documents"])


# ====================================================== 文档操作 ======================================================
@router.post(
    "", response_model=DocumentRead, status_code=201, operation_id="uploadDocument"
)
async def upload_document(
    session: DbSession,
    background_tasks: BackgroundTasks,
    file: Annotated[
        UploadFile, File(..., description="待上传文档（PDF / DOCX / Markdown / HTML）")
    ],
) -> DocumentRead:
    """上传文档：写入 COS、落库后立即返回，解析与向量化通过 BackgroundTasks 异步进行。"""
    service = DocumentService(session)
    document = await service.upload(file, background_tasks)
    return DocumentRead.model_validate(document)


@router.get("", response_model=DocumentListResponse, operation_id="listDocuments")
async def list_documents(
    session: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: Annotated[
        DocumentStatusValue | None, Query(description="按文档状态筛选")
    ] = None,
) -> DocumentListResponse:
    """获取文档列表"""
    service = DocumentService(session)
    items, total = await service.list_documents(
        page, page_size, status=DocumentStatus(status) if status else None
    )

    return DocumentListResponse(
        items=[DocumentRead.model_validate(d) for d in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{document_id}", response_model=DocumentRead, operation_id="getDocument")
async def get_document(document_id: UUID, session: DbSession) -> DocumentRead:
    """根据 document_id 获取文档信息"""
    service = DocumentService(session)
    document = await service.get(document_id)
    return DocumentRead.model_validate(document)


@router.delete("/{document_id}", status_code=204, operation_id="deleteDocument")
async def delete_document(document_id: UUID, session: DbSession) -> Response:
    """根据 document_id 删除文档信息"""
    service = DocumentService(session)
    await service.delete(document_id)
    return Response(status_code=204)


@router.post(
    "/{document_id}/retry", response_model=DocumentRead, operation_id="retryDocument"
)
async def retry_document(
    document_id: UUID, session: DbSession, background_tasks: BackgroundTasks
) -> DocumentRead:
    """重新触发 ingest"""
    service = DocumentService(session)
    document = await service.retry(document_id, background_tasks)
    return DocumentRead.model_validate(document)


# ====================================================== 文件下载和预览 ======================================================
# DOCX 即便 ?download=0 也强制 attachment：浏览器无法内联渲染 DOCX
_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@router.get("/{document_id}/file", operation_id="downloadDocument")
async def download_document(
    document_id: UUID,
    session: DbSession,
    download: Annotated[
        int, Query(ge=0, le=1, description="1=强制下载, 0=尝试内联预览")
    ] = 0,
) -> Response:
    """返回文档原始字节。
    - PDF / HTML / Markdown：可在浏览器内联预览
    - DOCX：浏览器无法渲染，强制 attachment
    """
    service = DocumentService(session)
    document = await service.get(document_id)
    content = await service.file_service.download(document.cos_object_key)

    force_attachment = download == 1 or document.mime_type == _DOCX_MIME
    disposition = "attachment" if force_attachment else "inline"
    # RFC 5987 编码非 ASCII 文件名，避免中文文件名报错

    filename_quoted = quote(document.name, safe="")

    return Response(
        content=content,
        media_type=document.mime_type,
        headers={
            "Content-Disposition": (
                f"{disposition}; filename*=UTF-8''{filename_quoted}"
            ),
        },
    )


# ====================================================== chunk预览 ======================================================
@router.get(
    "/{document_id}/chunks",
    response_model=DocumentChunkListResponse,
    operation_id="listDocumentChunks",
)
async def list_document_chunks(
    document_id: UUID,
    session: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> DocumentChunkListResponse:
    """获取某个文档的所有 chunk 列表"""
    service = DocumentService(session)
    items, total, stats = await service.list_chunks(document_id, page, page_size)

    return DocumentChunkListResponse(
        items=[DocumentChunkRead.from_orm_chunk(c) for c in items],
        total=total,
        page=page,
        page_size=page_size,
        stats=DocumentChunkStats(
            total=stats.total,
            avg_length=stats.avg_length,
            min_length=stats.min_length,
            max_length=stats.max_length,
        )
        if stats is not None
        else None,
    )


@router.get(
    "/{document_id}/chunks/{chunk_id}",
    response_model=DocumentChunkDetail,
    operation_id="getDocumentChunk",
)
async def get_document_chunk(
    document_id: UUID, chunk_id: UUID, session: DbSession
) -> DocumentChunkDetail:
    """获取指定文档下某一条 chunk"""
    service = DocumentService(session)
    chunk = await service.get_chunk(document_id, chunk_id)
    return DocumentChunkDetail.from_orm_chunk(chunk)
