from app.core.config import settings
from app.llm.prompts import REFUSAL_ANSWER
from app.retrieval.vector_retriever import VectorRetriever
from app.workflows.rag_state import RAGState
from sqlalchemy.ext.asyncio import AsyncSession


async def retrieve(state: RAGState, session: AsyncSession) -> RAGState:
    retrieve = VectorRetriever(session)

    query = state.get("query")
    if query is None:
        raise ValueError("RAGState 缺少 query")

    chunks = await retrieve.search(query, top_k=settings.retrieval_top_k)

    # 拒答：触发拒答的条件有两种：
    # ● 压根没召回到 chunk
    # ● Top1 的余弦相似度低于阈值 RETRIEVAL_MIN_SCORE

    refused = not chunks or chunks[0].score < settings.retrieval_min_score

    update: RAGState = {"retrieved_chunks": chunks, "refused": refused}

    # 任何一条命中就把 refused=True 写回 state，并把 answer 直接置成 REFUSAL_ANSWER，这样 service 层在拿到 state 后只需要看 refused 字段就能决定要不要调 LLM。
    if refused:
        update["answer"] = REFUSAL_ANSWER

    return update
