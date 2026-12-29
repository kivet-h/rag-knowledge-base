from app.core.config import settings
from app.llm.query_rewriter import get_query_rewriter
from app.workflows.rag_state import RAGState


async def route_query(state: RAGState) -> RAGState:
    """query优化：通过LLM决策路由（"original", "rewrite", "hyde", "multi_query"）

    会更新 state 以下字段：
    - route："original", "rewrite", "hyde", "multi_query"
    - query：要喂给向量检索的查询文本（rewrite/hyde 路径下是改写文本，其余是原问题）
        - original：query=原问题（前端传入）
        - rewrite：改写后的问题
        - hyde：假设答案
        - multi_query：原问题（前端传入）

    余下三个字段按 route 选择性填充，便于前端调试展示和落库
    - rewritten_query：result.route == "rewrite"时更新
    - hyde_answer：result.route == "hyde"时更新
    - multi_queries：result.route == "multi_query"时更新
    """
    if not settings.query_route_enabled:
        return {"route": "original"}

    # 拿到数据结构：
    # QueryRouteResult(
    #     route: QueryRoute
    #     query: str
    #     rewritten_query: str | None = None
    #     hyde_answer: str | None = None
    #     multi_queries: list[str] | None = None
    # )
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
