from app.workflows.rag_state import RAGState


async def normalize_query(state: RAGState) -> RAGState:
    """初始化检索 query：把用户原始问题透传给 state.query（后续 route_query 可能覆盖）

    会更新 state 以下字段：
    - query: 将 state.question 拿到透传给query
    """
    return {"query": state.get("question", "")}
