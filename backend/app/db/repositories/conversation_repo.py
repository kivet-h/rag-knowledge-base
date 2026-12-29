"""会话仓库"""

from collections.abc import Sequence
from uuid import UUID

from app.db.models import Conversation, Message, MessageRole
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload


class ConversationRepository:
    """数据访问层：会话/消息操作

    作用：
    把对会话表（conversations）、消息表（messages）的一系列操作，封装成一个类，每个方法对应一个动作。

    注意：
    - ConversationRepository 类自己不建数据库连接、不提交事务，只负责 “把 Python 对象和 SQL 语句互相翻译”。
    - 具体最终与数据库建立连接、提交事务的操作，是在使用此类的业务层中

    具体功能：
    - create：创建新会话
    - get: 根据会话id获取会话信息
    - list_message: 按时间正序返回所有消息（含引用）。前端展示历史用
    - recent_messages：取最近 N 条消息，按时间正序返回
    - add_messages：向数据库中添加消息
    - make_user_message：静态方法，组装单条用户消息的 Message ORM 对象，用于传给add_messages添加消息
    - make_assistant_message：静态方法，组装单条AI消息的 Message ORM 对象，用于传给add_messages添加消息
    """

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(self, title: str = "新对话") -> Conversation:
        """创建新会话"""
        conversation = Conversation(title=title)
        self.session.add(conversation)
        await self.session.flush()
        return conversation

    async def get(self, conversation_id: UUID) -> Conversation | None:
        """根据会话id获取会话信息"""
        return await self.session.get(Conversation, conversation_id)

    async def list_message(self, conversation_id: UUID) -> list[Message]:
        """按时间正序返回所有消息（含引用）。前端展示历史用"""
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc(), Message.id.asc())
            .options(selectinload(Message.citations))
        )

        return list((await self.session.execute(stmt)).scalars().all())

    async def recent_messages(self, conversation_id: UUID, limit) -> list[Message]:
        """取最近 N 条消息，按时间正序返回。"""
        if limit <= 0:
            return []

        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc(), Message.id.asc())
            .limit(limit)
        )
        rows = list((await self.session.execute(stmt)).scalars().all())
        return list(reversed(rows))

    async def add_messages(self, messages: Sequence[Message]) -> None:
        """向数据库中添加消息"""
        if not messages:
            return
        self.session.add_all(messages)
        await self.session.flush()

    @staticmethod
    def make_user_message(conversation_id: UUID, content: str) -> Message:
        """静态方法，组装单条用户消息的 Message ORM 对象，用于传给add_messages添加消息"""
        return Message(
            conversation_id=conversation_id, role=MessageRole.USER, content=content
        )

    @staticmethod
    def make_assistant_message(
        conversation_id: UUID, content: str, *, extra_metadata: dict | None = None
    ) -> Message:
        """静态方法，组装单条AI消息的 Message ORM 对象，用于传给add_messages添加消息"""
        return Message(
            conversation_id=conversation_id,
            role=MessageRole.ASSISTANT,
            content=content,
            extra_metadata=extra_metadata or {},
        )
