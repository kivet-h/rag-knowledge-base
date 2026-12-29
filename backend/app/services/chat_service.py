from collections.abc import AsyncIterable
from uuid import UUID

from app.core.exceptions import NotFoundError
from app.core.logging import get_logger
from app.db.models import AnswerCitation, Conversation, Message
from app.db.repositories.citation_repo import AnswerCitationRepository
from app.db.repositories.conversation_repo import ConversationRepository
from app.db.session import AsyncSessionLocal
from app.retrieval.vector_retriever import RetrievedChunk
from app.workflows.graph import get_rag_graph
from app.workflows.nodes import load_context, stream_generate
from app.workflows.rag_state import RAGState
from sqlalchemy.ext.asyncio import AsyncSession

logger = get_logger(__name__)


def _build_retrieval_meta(chunk: RetrievedChunk) -> dict:
    """混合检索调试元数据"""
    return {
        "sources": list(chunk.sources),
        "vector_rank": chunk.vector_rank,
        "vector_score": (
            round(chunk.vector_score, 4) if chunk.vector_score is not None else None
        ),
        "keyword_rank": chunk.keyword_rank,
        "keyword_score": (
            round(chunk.keyword_score, 4) if chunk.keyword_score is not None else None
        ),
        "rrf_score": (
            round(chunk.rrf_score, 6) if chunk.rrf_score is not None else None
        ),
    }


def _serialize_citation(chunk: RetrievedChunk, ordinal: int) -> dict:
    """citations SSE 事件载荷格式，与 CitationRead 对齐

    ordinal 必须显式传入：与 prompt 中给 LLM 看到的「片段 N」编号一致，
    前端按这个数字渲染 [N] 角标，避免后续顺序丢失导致引用串号。
    """
    return {
        "ordinal": ordinal,
        "chunk_id": str(chunk.chunk_id),
        "document_id": str(chunk.document_id),
        "document_name": chunk.document_name,
        "page_no": chunk.page_no,
        "section_path": chunk.section_path,
        "score": round(chunk.score, 4),
        "quote": chunk.content,
        "retrieval_meta": _build_retrieval_meta(chunk),
    }


def _build_query_route_payload(state: RAGState) -> dict:
    return {
        "route": state.get("route", "original"),
        "query": state.get("query", ""),
        "rewritten_query": state.get("rewritten_query"),
        "hyde_answer": state.get("hyde_answer"),
        "multi_queries": state.get("multi_queries"),
    }


def _serialize_agent_steps(state: RAGState) -> list[dict]:
    """agent_steps 的序列化结果，供 SSE（包在 {"steps": ...} 中）与 metadata（直接存数组）共用。

    state 内字段全部用原生 Python 类型，直接 JSON 序列化即可；这里做一层显式拷贝
    避免后续节点继续追加时影响已发出的事件 / 已持久化的 metadata。
    """
    return [dict(step) for step in state.get("agent_steps", [])]


class ChatService:
    """业务层：Chat 服务

    注意：
    - 非流式接口（创建会话 / 历史）使用 FastAPI 注入的请求级 session
    - 流式问答使用独立 session（与请求生命周期解耦），由 stream_answer 内部管理

    功能列表：
    - create_conversation：创建会话
    - get_conversation：根据会话id获取会话信息
    - list_messages: 按时间正序返回所有消息（含引用）。前端展示历史用
    - stream_answer：逐事件 yield SSE 载荷
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ================== 非流式接口 ==================
    async def create_conversation(self, title: str = "新对话") -> Conversation:
        """创建会话"""
        repo = ConversationRepository(self.session)

        conversation = await repo.create(title)
        await self.session.commit()
        await self.session.refresh(conversation)
        return conversation

    async def get_conversation(self, conversation_id: UUID) -> Conversation:
        """根据会话id获取会话信息"""
        repo = ConversationRepository(self.session)
        conversation = await repo.get(conversation_id)
        if conversation is None:
            raise NotFoundError("会话不存在")
        return conversation

    async def list_messages(
        self, conversation_id: UUID
    ) -> tuple[Conversation, list[Message]]:
        """按时间正序返回所有消息（含引用）。前端展示历史用

        返回数据结构:
        (会话本身, 全部历史消息（含引用）)
        """
        # 先校验会话存在，避免"空会话"和"会话不存在"被混淆
        conversation = await self.get_conversation(conversation_id)
        repo = ConversationRepository(self.session)
        messages = await repo.list_message(conversation_id)
        return conversation, messages

    # ================== 流式问答主链路 ==================
    async def stream_answer(
        self, conversation_id: UUID, question: str
    ) -> AsyncIterable[dict]:
        """逐事件 yield SSE 载荷。

        事件协议（与前端约定）：
            message_start → query_route → agent_steps → citations → token... → message_end
        任何阶段出错则改 yield error 并提前结束。
        """

        # 校验会话存在用 service 自带 session；流式跑用独立 session
        await self.get_conversation(conversation_id)

        async with AsyncSessionLocal() as session:
            try:
                state: RAGState = {
                    "conversation_id": conversation_id,
                    "question": question,
                }

                # 1. 加载上下文（仅历史消息，本轮 user 此刻尚未入库）。
                # load_context 是唯一需要 DB session 的节点，由 service 先填好再交给图。
                # load_context的作用是：将获取到的会话历史消息列表存入state.chat_history中
                state.update(await load_context(state, session))

                # 2. 跑 RAG 子图：normalize_query → route_query → 检索决策循环
                # 返回final_state值是一个普通 dict（类型上对应 RAGState，但 RAGState 是 total=False 的 TypedDict，所以实际有哪些键取决于执行路径，没写过的键不会出现）。
                final_state = await get_rag_graph().ainvoke(state)
                # 将final_state里的键合并进外层 state 字典，供后续 SSE 推送、落库和流式生成使用。
                state.update(final_state)  # type: ignore[arg-type]

                # 3. user 消息落库
                await self._persist_user_message(state, session)

                yield {
                    "event": "message_start",
                    "data": {"user_message_id": state.get("user_message_id", "")},
                }

                # 4. 把 query 路由结果推给前端调试面板（始终发送，前端按 route 选择渲染）
                yield {
                    "event": "query_route",
                    "data": _build_query_route_payload(state),
                }
                yield {
                    "event": "agent_steps",
                    "data": {"steps": _serialize_agent_steps(state)},
                }

                # 5. 拒答路径下不下发 citations，retrieved_chunks 可能还残留 agent 循环
                # 中途某一轮的候选（被 observe_context 判为不足），但语义上既然已经拒答，前端就不该再展示这些参考资料
                citations_payload = (
                    []
                    if state.get("refused")
                    else [
                        _serialize_citation(c, ordinal=i)
                        for i, c in enumerate(
                            state.get("retrieved_chunks", []), start=1
                        )
                    ]
                )
                yield {"event": "citations", "data": {"citations": citations_payload}}

                # 6. 生成：拒答直接走拒答文案；否则逐 token 流式
                if state.get("refused"):
                    yield {"event": "token", "data": {"delta": state.get("answer")}}
                else:
                    answer_parts: list[str] = []
                    async for delta in stream_generate(state):
                        answer_parts.append(delta)
                        yield {"event": "token", "data": {"delta": delta}}
                    state["answer"] = "".join(answer_parts)

                # 7. assistant 消息 + citations 同事务落库（保证两者原子）
                await self._persist_assistant_message(state, session)

                # 8. 落库成功后通知前端流正常结束，携带正式 message_id 和是否拒答
                yield {
                    "event": "message_end",
                    "data": {
                        "message_id": str(state.get("assistant_message_id", "")),
                        "refused": bool(state.get("refused")),
                    },
                }
            except Exception as exc:
                logger.exception(
                    "chat stream failed: conversation_id=%s", conversation_id
                )
                # 注意：user 消息可能已在前面独立 commit，这里只回滚未提交的部分
                # （比如 assistant 写入中途失败）。保留 user 消息便于前端排查 / 重试。
                await session.rollback()
                yield {
                    "event": "error",
                    "data": {
                        "code": "chat_stream_failed",
                        "message": str(exc).strip() or "问答处理失败",
                    },
                }

    async def _persist_user_message(
        self, state: RAGState, session: AsyncSession
    ) -> None:
        """流式开始前先把 user 消息落库并 commit。
        必须在 load_context 之后调用：load_context 读到的"历史消息"不应包含本轮提问。
        """
        conversation_id = state.get("conversation_id")

        if not conversation_id:
            raise ValueError("conversation_id 不存在")

        repo = ConversationRepository(session)

        user_msg = ConversationRepository.make_user_message(
            conversation_id, content=state.get("question", "")
        )
        await repo.add_messages([user_msg])
        await session.commit()
        # Q：这里的id是怎么来的？
        # A：在消息表中（backend/app/db/models.py——Message）有：
        # id: Mapped[UUID] = mapped_column(
        #     PGUUID(as_uuid=True), primary_key=True, default=uuid4
        # )
        # 所以id的来源是：主键默认值在 flush 时由 ORM 自动生成的
        state["user_message_id"] = user_msg.id

    async def _persist_assistant_message(
        self, state: RAGState, session: AsyncSession
    ) -> None:
        """流式生成结束后落库 assistant 消息及其引用，单事务保证两者原子。"""
        conversation_id = state.get("conversation_id")
        refused = state.get("refused")

        if not conversation_id:
            raise ValueError("conversation_id 不存在")

        conv_repo = ConversationRepository(session)
        citation_repo = AnswerCitationRepository(session)

        assistant_msg = conv_repo.make_assistant_message(
            conversation_id,
            content=state.get("answer", ""),
            extra_metadata={
                "refused": bool(refused),
                "query_route": _build_query_route_payload(state),
                "agent_steps": _serialize_agent_steps(state),
            },
        )
        await conv_repo.add_messages([assistant_msg])

        if not refused:
            citations = [
                AnswerCitation(
                    message_id=assistant_msg.id,
                    ordinal=ordinal,
                    document_id=chunk.document_id,
                    chunk_id=chunk.chunk_id,
                    document_name=chunk.document_name,
                    page_no=chunk.page_no,
                    quote=chunk.content,
                    retrieval_meta=_build_retrieval_meta(chunk),
                )
                for ordinal, chunk in enumerate(
                    state.get("retrieved_chunks", []), start=1
                )
            ]
            await citation_repo.bulk_add(citations)

        await session.commit()
        state["assistant_message_id"] = assistant_msg.id
