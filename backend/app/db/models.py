from datetime import datetime
from enum import Enum
from uuid import UUID, uuid4

from app.core.config import settings
from app.db.base import Base
from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Computed,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship


# 继承 str, Enum 是个常见的写法，这样的枚举既能用 DocumentStatus.READY 取值，也能直接和字符串比较、序列化成 JSON 时输出 "ready"。
class DocumentStatus(str, Enum):
    """文档生命周期状态。

    uploading: 已写入 COS、入库前
    parsing:   Docling 解析中
    indexing:  切分 + 向量化 + 写 chunks 中
    ready:     可被检索
    failed:    任意阶段失败
    """

    UPLOADING = "uploading"
    PARSING = "parsing"
    INDEXING = "indexing"
    READY = "ready"
    FAILED = "failed"


class Document(Base):
    """文档表"""

    __tablename__ = "documents"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    # sha256 十六进制串长度 64；唯一约束保证文件级幂等
    # 用文件内容的 sha256，并且加 unique=True 索引。之后的 service 层只要查一下这个字段就能做幂等，同一份文件上传 N 次只入库一次
    file_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)

    # storage_provider="cos 留出未来扩展其他对象存储服务的空间
    storage_provider: Mapped[str] = mapped_column(
        String(32), nullable=False, default="cos"
    )
    cos_bucket: Mapped[str] = mapped_column(String(128), nullable=False)
    cos_object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    cos_region: Mapped[str] = mapped_column(String(64), nullable=False)

    status: Mapped[DocumentStatus] = mapped_column(
        String(32), nullable=False, default=DocumentStatus.UPLOADING
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    # `back_populates="document"` 表示：对面 `DocumentChunk` 有一个叫 `document` 的反向属性，两边互相绑定。
    # relationship 的 cascade="all, delete-orphan" + passive_deletes=True 配合外键的 ON DELETE CASCADE，删文档时自动连带删掉所有 chunk，不用业务代码手动清理
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan", passive_deletes=True
    )


class DocumentChunk(Base):
    """文档 chunk 表"""

    __tablename__ = "document_chunks"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    document_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # 维度由 settings.embedding_dim 控制，迁移时同步固化
    embedding: Mapped[list[float]] = mapped_column(
        Vector(settings.embedding_dim), nullable=False
    )

    page_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    # md5(content) 增量索引依据
    chunk_hash: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    extra_metadata: Mapped[dict] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict
    )
    # 中文全文检索索引列。
    # GENERATED ALWAYS 由 PostgreSQL 根据 content 自动维护，应用层不写、只读。
    # SQLAlchemy 看到 Computed(persisted=True) 会自动从 INSERT/UPDATE 中排除该列。
    # Computed(..., persisted=True) 是 SQLAlchemy 2.0 对 PostgreSQL GENERATED ALWAYS ... STORED 的标准映射。声明后 SQLAlchemy 会自动从 INSERT / UPDATE 语句中排除这一列，应用代码完全不需要关心它的存在。
    content_tsv: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('chinese_zh', content)", persisted=True),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # `back_populates="chunks"` 对应上面 Document 的 `chunks`
    document: Mapped[Document] = relationship(back_populates="chunks")


class MessageRole(str, Enum):
    """消息角色"""

    USER = ("user",)
    ASSISTANT = ("assistant",)
    SYSTEM = "system"


class Conversation(Base):
    """会话表"""

    __tablename__ = "conversations"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    title: Mapped[str] = mapped_column(String(256), nullable=False, default="新对话")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # 这行代码不是数据库列，不会在 `conversations` 表里多出任何字段。
    # 它是 SQLAlchemy 的 `relationship()`，作用是在 Python 对象层面把 `Conversation` 和 `Message` 连成「一对多」，
    # 同时一次性声明三件事：双向绑定、删除怎么处理、按什么顺序取出来。
    # `relationship` 的返回值不是数据，是一个**描述符（descriptor）**。真正取数据是在你**访问** `conversations.messages` 的那一刻（懒加载）才发 SQL。
    # "Message"加引号：字符串是**前向引用**。`Conversation` 类写在 `Message` 前面，此时 `Message` 还没定义，直接写会 `NameError`，加引号让 SQLAlchemy 运行时再解析
    messages: Mapped[list["Message"]] = relationship(
        # 双向绑定的「回指」。它表示：我这边叫 `messages`，对面 `Message` 类里有个叫 `conversation` 的属性指回我
        back_populates="conversation",
        # 这是**ORM 层（Python 层）**的级联规则，只作用于「通过 ORM 操作对象」的场景。
        # - `all` = `save-update, merge, refresh-expire, expunge, delete` 的集合。日常最常感知到的是 `save-update`：把子对象 append 进父的列表，`commit` 时子对象会被**自动 INSERT**，不需要你单独 `session.add(msg)`。
        # - `delete-orphan` = 「孤儿删除」。子对象一旦**从父的集合里被移除**（不再属于任何父），就视为孤儿，flush 时 `DELETE`。
        cascade="all, delete-orphan",
        # 让 ORM **不要插手**子对象的删除，把这件事完全交给数据库的 `ON DELETE CASCADE`（就是 `Message.conversation_id` 上那个 `ondelete="CASCADE"`）。
        passive_deletes=True,
        # 决定 `conv.messages` 这个列表里元素的**顺序**，等价于 SQL 的 `ORDER BY messages.created_at`。
        order_by="Message.created_at",
    )


class Message(Base):
    """消息表（会话里的每一条消息）"""

    __tablename__ = "messages"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    conversation_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[MessageRole] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # 行把 Python 属性 `Message.extra_metadata`（一个 dict）映射成 PostgreSQL 的 `JSONB` 列，**并且数据库里这一列的名字叫 `metadata`，不叫 `extra_metadata`**
    # Python 侧属性叫 extra_metadata，数据库列名映射到 metadata，避开 SQLAlchemy 自身的保留属性 Base.metadata
    extra_metadata: Mapped[dict] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")
    citations: Mapped[list["AnswerCitation"]] = relationship(
        back_populates="message",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="AnswerCitation.ordinal",
    )


class AnswerCitation(Base):
    """assistant 消息引用的 chunk 快照。
    冗余 page_no / quote 作用：原 chunk 后续可能被增量索引覆盖或文档被删除，
    历史会话仍要能展示当时的引用原文。
    """

    __tablename__ = "answer_citations"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    message_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # prompt 中给 LLM 看到的「片段 N」编号，从 1 开始
    # 持久化下来才能保证刷新后引用顺序与 LLM 当时看到的一致（id 是随机 UUID 不能用来排序）
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    # 原 chunk / 文档可能被删除，所以 ON DELETE SET NULL，保留快照
    # 原文档或 chunk 被删除时，引用记录本身要保留下来
    # 这条规则配合冗余的 document_name / page_no / quote 三个字段，就能保证删了文档，历史会话里的引用面板还能看到当时引用的原文。
    document_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="SET NULL"),
        nullable=True,
    )
    chunk_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_chunks.id", ondelete="SET NULL"),
        nullable=True,
    )
    document_name: Mapped[str] = mapped_column(String(512), nullable=False)
    page_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quote: Mapped[str] = mapped_column(Text, nullable=False)

    message: Mapped[Message] = relationship(back_populates="citations")

    # 混合检索调试元数据：sources / vector_rank / keyword_rank / *_score / rrf_score
    # 用 JSONB 而非拆列，后续 reranker 章节会继续往里加字段，schema 不稳定时更友好
    retrieval_meta: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
