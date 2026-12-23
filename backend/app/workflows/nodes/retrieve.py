from app.core.config import settings
from app.llm.prompts import REFUSAL_ANSWER
from app.retrieval.vector_retriever import RetrievedChunk, VectorRetriever
from app.workflows.rag_state import RAGState
from sqlalchemy.ext.asyncio import AsyncSession


async def retrieve(state: RAGState, session: AsyncSession) -> RAGState:
    retrieve = VectorRetriever(session)
    top_k = settings.retrieval_top_k

    if state.get("route") == "multi_query" and state.get("multi_queries"):
        bundles: list[list[RetrievedChunk]] = []
        for sub_query in state.get("multi_queries") or []:
            bundles.append(await retrieve.search(sub_query, top_k))
        chunks = _merge_chunks(bundles, top_k=top_k)
    else:
        chunks = await retrieve.search(state.get("query", ""), top_k)

    # 拒答：触发拒答的条件有两种：
    # ● 压根没召回到 chunk
    # ● Top1 的余弦相似度低于阈值 RETRIEVAL_MIN_SCORE
    refused = not chunks or chunks[0].score < settings.retrieval_min_score

    update: RAGState = {"retrieved_chunks": chunks, "refused": refused}

    # 任何一条命中就把 refused=True 写回 state，并把 answer 直接置成 REFUSAL_ANSWER，这样 service 层在拿到 state 后只需要看 refused 字段就能决定要不要调 LLM。
    if refused:
        update["answer"] = REFUSAL_ANSWER

    return update


def _merge_chunks(
    bundles: list[list[RetrievedChunk]], top_k: int
) -> list[RetrievedChunk]:
    best: dict[str, RetrievedChunk] = {}
    for bundle in bundles:
        for chunk in bundle:
            key = str(chunk.chunk_id)
            prev = best.get(key)
            if prev is None or prev.score < chunk.score:
                best[key] = chunk

    # 返回一个新列表；按score排序；默认从小到大，reverse=True后从大到小
    ranked = sorted(best.values(), key=lambda c: c.score, reverse=True)
    return ranked[:top_k]
