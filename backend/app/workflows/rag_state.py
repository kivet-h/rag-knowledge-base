from typing import Literal, TypedDict
from uuid import UUID

from app.db.models import Message
from app.retrieval.vector_retriever import RetrievedChunk

QueryRoute = Literal["original", "rewrite", "hyde", "multi_query"]


# total=False —— 所有字段都是可选的，谁产出谁写，缺了不算错
class RAGState(TypedDict, total=False):
    # 输入
    conversation_id: UUID
    question: str

    # load_context 产出
    chat_history: list[Message]

    # normalize_query 产出
    query: str

    # route_query 产出
    # 实际采用的策略；
    route: QueryRoute
    # route_query 节点会覆盖 state["query"]：
    # ● rewrite 路径下把它换成改写后的问题
    rewritten_query: str | None
    # ● hyde 路径下把它换成假设答案
    hyde_answer: str | None
    # ● multi_query 路径下保留原问题但另外补充 multi_queries
    multi_queries: list[str] | None

    # retrieve 产出
    retrieved_chunks: list[RetrievedChunk]
    # 是否触发拒答（检索不足）。True 时跳过 generate
    refused: bool

    # Agentic RAG 循环：plan_retrieval / observe_context 产出
    # agent_steps 每一项形如 {round, action, reason, route, query, retrieved_count, top_score, sufficient}
    # 由 plan_retrieval 追加"决策"字段、observe_context 回填"观察"字段，避免分两条记录
    agent_steps: list[dict]
    retrieval_round: int
    # observe_context 判定本轮候选是否足够；True 时图走向 END
    context_sufficient: bool

    # generate 产出
    answer: str

    # chat_service 落库后回写
    user_message_id: UUID
    assistant_message_id: UUID
