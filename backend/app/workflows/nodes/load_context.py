from app.core.config import settings
from app.db.repositories.conversation_repo import ConversationRepository
from app.workflows.rag_state import RAGState
from sqlalchemy.ext.asyncio import AsyncSession


async def load_context(state: RAGState, session: AsyncSession) -> RAGState:
    """获取会话历史消息，用于上下文加载

    会更新 state 以下字段：
    - chat_history：将获取到的会话历史消息列表存入chat_history中
    """
    conversation_id = state.get("conversation_id")
    if conversation_id is None:
        raise ValueError("RAGState 缺少 conversation_id")

    repo = ConversationRepository(session)

    # 取最近 N（settings.chat_history_window * 2） 条消息，按时间正序返回
    # 数据格式类型：假设会话里已有两轮对话，返回的 history 大致如下
    # history = [
    #     Message( # Message类型是app.db.models.Message
    #         id=UUID("6f1c...a1"),
    #         conversation_id=UUID("3b9e...f0"),
    #         role="user",                       # 实际是 MessageRole.USER（str 枚举）
    #         content="差旅住宿标准是多少？",
    #         extra_metadata={},
    #         created_at=datetime(2026, 12, 28, 10, 0, 1, tzinfo=timezone.utc),
    #     ),
    #     Message(
    #         id=UUID("9a2d...b7"),
    #         conversation_id=UUID("3b9e...f0"),
    #         role="assistant",                  # MessageRole.ASSISTANT
    #         content="一线城市住宿标准为每晚不超过 600 元 [1]。",
    #         extra_metadata={},                 # 数据库列名是 metadata，Python 属性名是 extra_metadata
    #         created_at=datetime(2026, 12, 28, 10, 0, 4, tzinfo=timezone.utc),
    #     ),
    #     Message(
    #         id=UUID("c4e8...d3"),
    #         conversation_id=UUID("3b9e...f0"),
    #         role="user",
    #         content="那餐补呢？",
    #         extra_metadata={},
    #         created_at=datetime(2026, 12, 28, 10, 1, 10, tzinfo=timezone.utc),
    #     ),
    #     Message(
    #         id=UUID("e7b0...92"),
    #         conversation_id=UUID("3b9e...f0"),
    #         role="assistant",
    #         content="餐补每日 100 元 [1]。",
    #         extra_metadata={},
    #         created_at=datetime(2026, 12, 28, 10, 1, 13, tzinfo=timezone.utc),
    #     ),
    # ]
    history = await repo.recent_messages(
        conversation_id, limit=settings.chat_history_window * 2
    )

    return {"chat_history": history}
