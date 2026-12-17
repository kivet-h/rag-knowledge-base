"""文本切分"""

import hashlib

from app.core.config import settings
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter


def _build_splitter() -> RecursiveCharacterTextSplitter:
    return RecursiveCharacterTextSplitter(
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
        # langChain 默认的 `["\n\n", "\n", " ", ""]` 明显是给英文的 ——
        # 中文段落里没有空格分隔，按空格切会把 “口令长度不得少于” 切成碎片。
        # 这里插入了 `。！？；，` 五个中文标点，让切分优先停在语义断点上。
        # 注意列表里**没有英文句号 `.`**，因为中文文档里的 `.` 多半是小数点或列表序号，按它切反而会切碎数字。
        separators=["\n\n", "\n", "。", "！", "？", "；", "，", " ", ""],
        # 按字符数计量，不是 token。中文 1 个字 = 1，英文 1 个字母 = 1
        length_function=len,
        is_separator_regex=False,
    )


def split(documents: list[Document]) -> list[Document]:
    splitter = _build_splitter()
    chunks = splitter.split_documents(documents)

    # 给每个 chunk 补上两个元数据 chunk_index 和 chunk_hash。
    # chunk_index 是切分顺序，用来在前端按顺序展示；
    # chunk_hash 是对 `page_content` 算的 md5，得到 32 位十六进制串
    for index, chunk in enumerate(chunks):
        chunk.metadata["chunk_index"] = index
        chunk.metadata["chunk_hash"] = hashlib.md5(
            chunk.page_content.encode("utf-8")  # `hashlib` 只吃 bytes，中文必须先编码
        ).hexdigest()

    return chunks
