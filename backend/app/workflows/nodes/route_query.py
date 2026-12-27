from app.core.config import settings
from app.llm.query_rewriter import get_query_rewriter
from app.workflows.rag_state import RAGState


async def route_query(state: RAGState) -> RAGState:
    """query优化路由（"original", "rewrite", "hyde", "multi_query"）

    这个节点，会更新 state 的以下字段：
    - route："original", "rewrite", "hyde", "multi_query"
    - rewritten_query：route == "rewrite"
    - hyde_answer：route == "hyde"
    - multi_queries：route == "multi_query"
    """
    if not settings.query_route_enabled:
        return {"route": "original"}

    result = await get_query_rewriter().optimize(
        question=state.get("question", ""), multi_query_count=settings.multi_query_count
    )

    update: RAGState = {"route": result.route, "query": result.query}
    if result.rewritten_query is not None:
        update["rewritten_query"] = result.rewritten_query
    if result.hyde_answer is not None:
        update["hyde_answer"] = result.hyde_answer
    if result.multi_queries is not None:
        update["multi_queries"] = result.multi_queries

    return update
