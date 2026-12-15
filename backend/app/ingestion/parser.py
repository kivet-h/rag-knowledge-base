"""使用Docling解析文件：
FileService.download(object_key) → bytes
        ↓
parser：bytes → Markdown 字符串
"""

import asyncio
import io

from app.core.exceptions import AppException
from app.core.logging import get_logger
from docling.datamodel.base_models import DocumentStream
from docling.document_converter import DocumentConverter
from langchain_core.documents import Document

logger = get_logger(__name__)


class DocumentParseError(AppException):
    code = "document_parse_error"
    message = "文档解析失败"
    http_status = 400


_converter: DocumentConverter | None = None


async def _get_converter() -> DocumentConverter:
    """`DocumentConverter()` 是**重量级构造**：
    它内部会注册各个格式的 backend、加载版面分析模型和表格识别模型（首次还会从 HuggingFace 下模型文件）。
    如果你每次解析都 `DocumentConverter()`，那就是每个文件都重新加载一遍模型 —— 单份文档的解析时间可能从 3 秒变成 30 秒，内存也会反复涨落。"""
    global _converter
    if _converter is None:
        _converter = DocumentConverter()
    return _converter


async def _convert_async(fileName: str, content: bytes) -> str:
    """**把字节变成 Markdown**
    - `io.BytesIO(content)` 把内存里的 bytes 包成**类文件对象**，让只认真文件句柄的库也能读；
    - `DocumentStream(name=..., stream=...)` 给它贴上文件名（格式判断依据）；
    - `.convert(source)` 返回一个转换结果对象，`result.document` 是 Docling 的统一文档模型（树形的 layout + 文本 + 表格），`.export_to_markdown()` 才把它序列化成 Markdown 字符串
    """
    source = DocumentStream(name=fileName, stream=io.BytesIO(content))
    result = _get_converter().convert(source)
    return result.document.export_to_markdown()


async def parse(fileName: str, content: bytes) -> list[Document]:
    """解析并转成 LangChain Document 列表"""

    try:
        markdown = await asyncio.to_thread(_convert_async, fileName, content)
    except Exception as exc:
        logger.exception("docling parse failed: %s", fileName)
        raise DocumentParseError(f"Docling 解析失败：{exc}") from exc

    if markdown is None:
        raise DocumentParseError("解析结果为空，文档可能损坏或不支持")

    return [Document(page_content=markdown, metadata={"source": fileName})]
