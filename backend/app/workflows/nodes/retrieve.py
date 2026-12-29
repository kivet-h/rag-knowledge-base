from app.core.config import settings
from app.llm.prompts import REFUSAL_ANSWER
from app.retrieval.hybrid_retriever import HybridRetriever
from app.retrieval.vector_retriever import RetrievedChunk
from app.workflows.rag_state import RAGState


async def retrieve(
    state: RAGState,
) -> RAGState:
    """检索节点：向量和关键字两路并发召回 + RRF 融合 + 取 final Top-K。

    特殊处理：
    如果是multi_query路由，先把所有子查询结果按 chunk_id 去重（同一 chunk 保留 rrf_score 最高的那条），再降序取前 final_top_k

    会更新 state 以下字段：
    - retrieved_chunks：检索回来得到的，按rrf_score排序，分数最高的前final_top_k个chunks list
    - refused：是否拒答
    - answer: 拒答时，answer设置成拒答的回答文案
    """
    retrieve = HybridRetriever()
    recall_top_k = settings.retrieval_recall_top_k
    final_top_k = settings.retrieval_top_k

    if state.get("route") == "multi_query" and state.get("multi_queries"):
        # 各子查询独立走 hybrid 检索，再合并；不做嵌套 RRF
        bundles: list[list[RetrievedChunk]] = []
        for sub_query in state.get("multi_queries") or []:
            bundles.append(
                await retrieve.search(
                    sub_query, recall_top_k=recall_top_k, final_top_k=final_top_k
                )
            )
        chunks = _merge_chunks(bundles, top_k=final_top_k)
    else:
        chunks = await retrieve.search(
            state.get("query", ""), recall_top_k=recall_top_k, final_top_k=final_top_k
        )

    # 拒答：触发拒答的条件有两种：
    # ● 压根没召回到 chunk
    # ● Top1 的余弦相似度低于阈值 RETRIEVAL_MIN_SCORE
    refused = _should_refuse(chunks)

    update: RAGState = {"retrieved_chunks": chunks, "refused": refused}

    # 任何一条命中就把 refused=True 写回 state，并把 answer 直接置成 REFUSAL_ANSWER，这样 service 层在拿到 state 后只需要看 refused 字段就能决定要不要调 LLM。
    if refused:
        update["answer"] = REFUSAL_ANSWER

    return update


def _should_refuse(chunks: list[RetrievedChunk]) -> bool:
    if not chunks:
        return True
    top = chunks[0]
    if top.vector_score is None:
        return True
    return top.vector_score < settings.retrieval_min_score


def _merge_chunks(
    bundles: list[list[RetrievedChunk]], top_k: int
) -> list[RetrievedChunk]:
    """multi_query 子查询结果合并：去重 + 取 Top-K。

    同一个 chunk 可能在多条子查询中都命中；保留 RRF 分最高的那条，
    再整体按 RRF 分降序取前 top_k。
    """
    best: dict[str, RetrievedChunk] = {}
    for bundle in bundles:
        for chunk in bundle:
            key = str(chunk.chunk_id)
            prev = best.get(key)
            if prev is None or (prev.rrf_score or 0.0) < (chunk.rrf_score or 0.0):
                best[key] = chunk

    # 返回一个新列表；按rrf_score排序；默认从小到大，reverse=True后从大到小
    ranked = sorted(best.values(), key=lambda c: c.rrf_score or 0.0, reverse=True)
    return ranked[:top_k]
