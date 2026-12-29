from app.core.config import settings
from app.core.logging import get_logger
from app.workflows.nodes import (
    normalize_query,
    observe_context,
    plan_retrieval,
    retrieve,
    route_query,
)
from app.workflows.rag_state import RAGState
from langgraph.graph import END, START, StateGraph

logger = get_logger(__name__)


def _after_plan(state: RAGState):
    """planner 决策为 refuse 时直接结束，避免再做无意义的检索。"""
    if state.get("agent_steps"):
        # 从agent_steps最后一个元素获取plan_retrieval节点返回的结果，如果action == "refuse"，则直接走结束。否则就继续去检索节点查
        last_action = state["agent_steps"][-1].get("action")
        if last_action == "refuse":
            return "end"
    return "retrieve"


def _after_observe(state: RAGState):
    """observe 后决定继续循环还是结束。

    结束条件（任一即停）：
    - 关闭了 agent loop（退化为单轮）
    - 本轮已足够（context_sufficient=True）
    - 达到 agent_max_rounds 上限
    """
    if not settings.agent_loop_enabled:
        # 如果配置中没有开启agent_loop_enabled，表示不走Agentic RAG，单轮的，直接结束
        return "end"
    if state.get("context_sufficient"):
        # observe_context节点设置的，表示当前答案是否足够回答问题，如果为True，则走结束
        return "end"
    if state.get("retrieval_round", 0) >= settings.agent_max_rounds:
        # 如果LLM的循环达到配置的上限，则走结束
        return "end"
    # 否则就走plan，即返回到 plan_retrieval 重新做检索决策/规划
    return "plan"


def _build_graph():
    builder = StateGraph(RAGState)

    builder.add_node("normalize_query", normalize_query)
    builder.add_node("route_query", route_query)
    builder.add_node("plan_retrieval", plan_retrieval)
    builder.add_node("retrieve", retrieve)
    builder.add_node("observe_context", observe_context)

    builder.add_edge(START, "normalize_query")
    builder.add_edge("normalize_query", "route_query")
    builder.add_edge("route_query", "plan_retrieval")
    builder.add_conditional_edges(
        "plan_retrieval", _after_plan, {"retrieve": "retrieve", "end": END}
    )
    builder.add_edge("retrieve", "observe_context")
    builder.add_conditional_edges(
        "observe_context", _after_observe, {"plan": "plan_retrieval", "end": END}
    )

    return builder.compile()


# _rag_graph 是模块加载时构建一次的全局单例。
_rag_graph = _build_graph()


def get_rag_graph():
    """对外暴露已编译好的子图；模块加载时一次编译，请求里直接复用。"""
    return _rag_graph
