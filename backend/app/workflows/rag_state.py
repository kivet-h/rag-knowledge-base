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
    # ● hyde 路径下把它换成假设答案
    # ● multi_query 路径下保留原问题但另外补充 ﻿multi_queries
    rewritten_query: str | None
    hyde_answer: str | None
    multi_queries: list[str] | None

    # retrieve 产出
    retrieved_chunks: list[RetrievedChunk]
    # 是否触发拒答（检索不足）。True 时跳过 generate
    refused: bool

    # generate 产出
    answer: str

    # chat_service 落库后回写
    user_message_id: UUID
    assistant_message_id: UUID
