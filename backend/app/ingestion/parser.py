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


def _get_converter() -> DocumentConverter:
    """`DocumentConverter()` 是**重量级构造**：
    它内部会注册各个格式的 backend、加载版面分析模型和表格识别模型（首次还会从 HuggingFace 下模型文件）。
    如果你每次解析都 `DocumentConverter()`，那就是每个文件都重新加载一遍模型 —— 单份文档的解析时间可能从 3 秒变成 30 秒，内存也会反复涨落。"""
    global _converter
    if _converter is None:
        _converter = DocumentConverter()
    return _converter


def _convert_async(fileName: str, content: bytes) -> str:
    """**把字节变成 Markdown**
    - `io.BytesIO(content)` 把内存里的 bytes 包成**类文件对象**，让只认真文件句柄的库也能读；
    - `DocumentStream(name=..., stream=...)` 给它贴上文件名（格式判断依据）；
    - `.convert(source)` 返回一个转换结果对象，`result.document` 是 Docling 的统一文档模型（树形的 layout + 文本 + 表格），`.export_to_markdown()` 才把它序列化成 Markdown 字符串
    """
    source = DocumentStream(name=fileName, stream=io.BytesIO(content))
    result = _get_converter().convert(source)
    return result.document.export_to_markdown()


async def parse(fileName: str, content: bytes) -> list[Document]:
    """使用Docling解析文件：
    FileService.download(object_key) → bytes
            ↓
    parser：bytes → Markdown 字符串

    注意：
    解析并转成的是 LangChain 的 Document 列表
    数据结构类似：
    Document(
        page_content="# 员工手册
        ## 第一章 总则
        ...整篇转换后的 Markdown 文本...", # Docling 的 export_to_markdown() 输出的【整个文档】完整 Markdown 字符串（标题、正文、表格都会转成 Markdown）
        metadata={
            "source": "员工手册.pdf",   # 目前只有 source，即传入的原始文件名 fileName
        },
        type="Document",              # LangChain 模型自带的固定字段
        id=None,                      # 默认 None，这里没有赋值
    )
    """

    try:
        markdown = await asyncio.to_thread(_convert_async, fileName, content)
    except Exception as exc:
        logger.exception("docling parse failed: %s", fileName)
        raise DocumentParseError(f"Docling 解析失败：{exc}") from exc

    if markdown is None:
        raise DocumentParseError("解析结果为空，文档可能损坏或不支持")

    return [Document(page_content=markdown, metadata={"source": fileName})]
