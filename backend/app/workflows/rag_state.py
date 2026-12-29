from typing import Literal, TypedDict
from uuid import UUID

from app.db.models import Message
from app.retrieval.vector_retriever import RetrievedChunk

QueryRoute = Literal["original", "rewrite", "hyde", "multi_query"]


# total=False —— 所有字段都是可选的，谁产出谁写，缺了不算错
class RAGState(TypedDict, total=False):
    # ====== 输入 ======
    # 当前会话id
    conversation_id: UUID
    # 前端传给后端的原始问题（最终流式输出的时候会传给LLM）
    question: str

    # ====== load_context 产出 ======
    chat_history: list[Message]

    # ====== normalize_query 产出 ======
    # 喂给检索的查询文本，不同路由时会进行不同变更：
    # - original：原问题（前端传入）
    # - rewrite：改写后的问题
    # - hyde：假设答案
    # - multi_query：原问题（前端传入）
    query: str

    # ====== route_query 产出 ======
    # 实际采用的策略："original", "rewrite", "hyde", "multi_query"
    route: QueryRoute
    # rewrite 路径下，存入改写后的问题
    rewritten_query: str | None
    # hyde 路径下，存入假设答案
    hyde_answer: str | None
    # multi_queries路径下，通过LLM把原问题改写成n个问题，再拆分成list存入
    multi_queries: list[str] | None

    # ====== retrieve 产出 ======
    retrieved_chunks: list[RetrievedChunk]
    # 是否触发拒答。True 时跳过 generate
    refused: bool

    # ====== Agentic RAG 循环：plan_retrieval / observe_context 产出 ======
    # agent_steps 每一项形如 {round, action, reason, route, query, retrieved_count, top_score, sufficient}
    # 由 plan_retrieval 追加"决策"字段、observe_context 回填"观察"字段，避免分两条记录
    agent_steps: list[dict]
    retrieval_round: int
    # observe_context 判定本轮候选是否足够；True 时图走向 END
    context_sufficient: bool

    # ====== generate 产出 ======
    answer: str

    # ====== chat_service 落库后回写 ======
    user_message_id: UUID
    assistant_message_id: UUID
