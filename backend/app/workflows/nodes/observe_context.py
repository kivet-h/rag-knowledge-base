from app.core.config import settings
from app.retrieval.vector_retriever import RetrievedChunk
from app.workflows.rag_state import RAGState


async def observe_context(state: RAGState) -> RAGState:
    """判定是否足够回答问题

    - 足够时，图走向END，随后由 chat_service 调 stream_generate 生成答案
    - 不足时，走 plan_retrieval 重新规划/重试检索

    会更新 state 以下字段：
    - agent_steps：向agent_steps最后一个元素中添加retrieved_count、top_score、sufficient三个字段
        - retrieved_count：state.retrieved_chunks的长度
        - top_score：top1的向量分数（state.retrieved_chunks[0].vector_score），四舍五入保留4位
        - sufficient：检索结果是否足够回答问题，足够回答条件：
            - state.retrieved_chunks有值 &&
            - state.retrieved_chunks[0].vector_score有值 &&
            - state.retrieved_chunks[0].vector_score >= settings.retrieval_min_score）
    - retrieval_round：state.retrieval_round + 1
    - context_sufficient：检索结果是否足够回答问题，足够回答条件同上
    """
    chunks: list[RetrievedChunk] = state.get("retrieved_chunks", [])
    sufficient = _is_sufficient(chunks)
    # 取top1的向量分数，四舍五入保留4位
    top_score = (
        round(chunks[0].vector_score, 4)
        if chunks and chunks[0].vector_score is not None
        else None
    )

    """
    前面plan_retrieval节点，只向agent_steps里添加了
    append(
        {
            "round": 1,
            "action": "initial",
            "reason": "首轮检索沿用 route_query 决策",
            "route": current_route,
            "query": current_query,
        }
    )
    注意：是agent_steps的最后一个元素，所以这里添加retrieved_count、top_score、sufficient也应该是向最后一个元素中添加
    """
    steps = state.get("agent_steps", [])
    if steps:
        last = dict(steps[-1])
        last["retrieved_count"] = len(chunks)
        last["top_score"] = top_score
        last["sufficient"] = sufficient
        steps[-1] = last

    return {
        "agent_steps": steps,
        "retrieval_round": state.get("retrieval_round", 0) + 1,
        "context_sufficient": sufficient,
    }


def _is_sufficient(chunks: list[RetrievedChunk]) -> bool:
    """判断检索结果是否足够回答问题
    与 retrieve._should_refuse 互补：Top1 语义相似度过阈值即视为足够。"""

    if not chunks:
        # 前面retrieve节点，向量/关键字混合检索+RRF融合+取final_top_k的结果list如果为空时，则标记成不足够回答问题
        return False
    top = chunks[0]
    if top.vector_score is None:
        # 如果top1的向量分数为None，则标记成不足够回答问题
        return False
    # 如果top1的向量分数≥settings.retrieval_min_score，则标记成足够回答问题，否则表示不足够
    return top.vector_score >= settings.retrieval_min_score
