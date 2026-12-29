from dataclasses import dataclass
from typing import get_args

from app.core.logging import get_logger
from app.llm.models import get_chat_model
from app.llm.prompts import (
    build_hyde_messages,
    build_multi_query_messages,
    build_rewrite_messages,
    build_route_messages,
)
from app.workflows.rag_state import QueryRoute

logger = get_logger(__name__)

_VALID_ROUTES: tuple[str, ...] = get_args(QueryRoute)


@dataclass(frozen=True)
class QueryRouteResult:
    """Query 优化的统一返回结构。

    - route：最终采用的策略（"original", "rewrite", "hyde", "multi_query"）
    - query：要喂给向量检索的查询文本（rewrite/hyde 路径下是改写文本，其余是原问题）

    余下三个字段按 route 选择性填充，便于前端调试展示和落库
    - rewritten_query：route == "rewrite"时填充
    - hyde_answer：route == "hyde"时填充
    - multi_queries：route == "multi_query"时填充
    """

    route: QueryRoute
    query: str
    rewritten_query: str | None = None
    hyde_answer: str | None = None
    multi_queries: list[str] | None = None


class QueryRewriter:
    """4 步 Query 优化的协同入口。所有 LLM 调用都走单例 ChatOpenAI。"""

    async def decide_route(self, question: str) -> QueryRoute:
        """通过调LLM，获取路由决策。

        返回内容只能是："original", "rewrite", "hyde", "multi_query"
        """
        messages = build_route_messages(question)
        response = await get_chat_model().ainvoke(messages)
        raw = _extract_text(response.content).strip().lower()
        # 模型偶尔会把策略名包在引号 / 句号里，这里做一次容错切词
        token = raw.strip("\"'`.。 ")
        if token in _VALID_ROUTES:
            return token  # type: ignore[return-value]
        logger.warning("query route 模型返回非法值，降级 original：raw=%r", raw)
        return "original"

    async def rewrite(self, question: str) -> str:
        """返回：LLM 改写后的查询文本（str）"""

        """message数据格式类似：
        message = [
            SystemMessage(
                content="你是一个查询改写助手。把用户问题改写成一个独立完整的检索查询：...",
                additional_kwargs={},
            ),
            HumanMessage(
                content="它和去年的标准相比有什么变化？",
                additional_kwargs={},
            ),
        ]
        """
        message = build_rewrite_messages(question)
        """response 数据结构类型：
        response = AIMessage(
            content="差旅住宿标准与去年相比有什么变化",     # 模型回复正文
            additional_kwargs={},                        # 部分模型放 tool_calls、reasoning 等
            response_metadata={
                "token_usage": {...},
                "model_name": "...",
                "finish_reason": "stop",
            },
            usage_metadata={"input_tokens": ..., "output_tokens": ..., "total_tokens": ...},
            id="chatcmpl-...",
            type="ai",
        )
        """
        response = await get_chat_model().ainvoke(message)
        """返回的是LLM改写后的查询文本

        把 content 统一成字符串（str 直接返回；list 时拼接各 dict 的 "text" 字段）。.strip() 去掉首尾空白。
        """
        return _extract_text(response.content).strip()

    async def hyde(self, question: str) -> str:
        message = build_hyde_messages(question)
        response = await get_chat_model().ainvoke(message)
        """返回的是LLM根据问题生成的假定答案，后续会把这个假定答案进行向量化，去向量数据库中进行比对查找答案
        
        把 content 统一成字符串（str 直接返回；list 时拼接各 dict 的 "text" 字段）。.strip() 去掉首尾空白。
        """
        return _extract_text(response.content).strip()

    async def multi_query(self, question: str, n: int) -> list[str]:
        # message 示例值：
        # message = [
        #     SystemMessage(content="...请把用户问题改写成 {n} 个..."), # 如果传入n=3，这里的{n} 已渲染成 3
        #     HumanMessage(content="对比差旅住宿标准和餐补规定")
        # ]
        message = build_multi_query_messages(question, n)
        # response 示例值：
        # AIMessage(content="差旅住宿标准是什么\n差旅餐补每日多少\n差旅报销流程有哪些",...)
        response = await get_chat_model().ainvoke(message)
        # text 示例值：
        # "差旅住宿标准是什么\n差旅餐补每日多少\n差旅报销流程有哪些"
        text = _extract_text(response.content).strip()
        # queries 示例值：
        # ["差旅住宿标准是什么", "差旅餐补每日多少", "差旅报销流程有哪些"]
        # 解释此行代码：若模型输出 "1. 差旅住宿标准是什么"、"- 差旅餐补每日多少"，.strip() 去掉字符串两端出现在字符集里的字符 --> ["差旅住宿标准是什么", "差旅餐补每日多少", "差旅报销流程有哪些"]
        queries = [line.strip(" -•*0123456789.、") for line in text.splitlines()]
        # 过滤空串后取前 n 条。比如n=3，则返回 ["差旅住宿标准是什么", "差旅餐补每日多少", "差旅报销流程有哪些"]
        return [q for q in queries if q][:n]

    async def apply_route(
        self, question: str, route: QueryRoute, multi_query_count: int
    ) -> QueryRouteResult:
        """已知目标 route 时，按 route 执行对应改写链路并填充 QueryRouteResult。

        与 optimize 的区别：
        optimize 内部先调 decide_route 判定 route，再调本方法分发；
        apply_route 跳过判定环节，直接按调用方给定的 route 执行——第 7 章 Agentic RAG
        在 switch_route 决策时由 planner 直接指定 route，复用这套分发逻辑补齐字段，
        避免在 plan_retrieval 节点里再写一遍 if-elif 与降级兜底。

        返回：
        QueryRouteResult(
            route: QueryRoute
            query: str
            rewritten_query: str | None = None
            hyde_answer: str | None = None
            multi_queries: list[str] | None = None
        )
        """
        try:
            if route == "rewrite":
                rewritten = await self.rewrite(question)
                # rewrite 返回空也降级，避免后续用空字符串去 embedding
                if not rewritten:
                    return QueryRouteResult(route="original", query=question)
                return QueryRouteResult(
                    route="rewrite", query=rewritten, rewritten_query=rewritten
                )
            if route == "hyde":
                hyde_answer = await self.hyde(question)
                # HyDE 用假设答案做检索；hyde_answer 字段额外保留同一份文本，供前端调试面板展示和落库审计
                if not hyde_answer:
                    return QueryRouteResult(route="original", query=question)
                return QueryRouteResult(
                    route="hyde", query=hyde_answer, hyde_answer=hyde_answer
                )
            if route == "multi_query":
                queries = await self.multi_query(question, multi_query_count)
                # 至少要有 2 条子查询才有意义，否则没必要多路召回
                if len(queries) < 2:
                    return QueryRouteResult(route="original", query=question)
                return QueryRouteResult(
                    route="multi_query", query=question, multi_queries=queries
                )
            return QueryRouteResult(route="original", query=question)
        except Exception:
            logger.exception(
                "apply_route 失败，降级到 original：route=%s question=%r",
                route,
                question,
            )
            return QueryRouteResult(route="original", query=question)

    async def optimize(self, question: str, multi_query_count: int) -> QueryRouteResult:
        """完整 4 选 1：先判定路由，再分发到 apply_route。任何一步失败降级 original。

        返回：
        QueryRouteResult(
            route: QueryRoute
            query: str
            rewritten_query: str | None = None
            hyde_answer: str | None = None
            multi_queries: list[str] | None = None
        )
        """
        try:
            # 调 LLM 获取，只能是："original", "rewrite", "hyde", "multi_query"
            route = await self.decide_route(question)
        except Exception:
            logger.exception(
                "query route 判定失败，降级到 original：question=%r", question
            )
            return QueryRouteResult(route="original", query=question)
        return await self.apply_route(question, route, multi_query_count)


_rewriter: QueryRewriter | None = None


def get_query_rewriter() -> QueryRewriter:
    global _rewriter
    if _rewriter is None:
        _rewriter = QueryRewriter()
    return _rewriter


def _extract_text(content: str | list[str | dict]) -> str:
    """兼容 langchain ChatModel 的 content 联合类型

    LLM返回的content可能是str 或 list[str | dict]，单独处理list[dict]格式的数据，把list.item.text拼接成字符串并返回
    """
    if isinstance(content, str):
        return content
    return "".join(part.get("text", "") for part in content if isinstance(part, dict))
