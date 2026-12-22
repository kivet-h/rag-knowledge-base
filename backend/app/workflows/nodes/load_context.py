from app.core.config import Settings
from app.db.repositories.conversation_repo import ConversationRepository
from app.workflows.rag_state import RAGState
from sqlalchemy.ext.asyncio import AsyncSession


async def load_context(state: RAGState, session: AsyncSession) -> RAGState:
    conversation_id = state.get("conversation_id")
    if conversation_id is None:
        raise ValueError("RAGState 缺少 conversation_id")

    repo = ConversationRepository(session)

    history = await repo.recent_messages(
        conversation_id, limit=Settings.chat_history_window * 2
    )

    return {"chat_history": history}
