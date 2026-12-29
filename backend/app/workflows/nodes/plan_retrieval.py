from app.core.config import settings
from app.llm.agent_planner import get_agent_planner
from app.llm.prompts import REFUSAL_ANSWER
from app.llm.query_rewriter import get_query_rewriter
from app.workflows.rag_state import QueryRoute, RAGState


async def plan_retrieval(state: RAGState) -> RAGState:
    """负责决策，是直接结束还是继续重新查

    - 第一轮：不调用LLM
    - 后续轮：
        - 通过get_agent_planner问一次LLM，后续该怎么做（"proceed", "rewrite_query", "switch_route", "refuse"）
        - 分别处理不同场景，修改state值

    会更新 state 以下字段：
    - 第一轮：
        - agent_steps：到此节点之前，已经通过 route_query 决策好了路由，这里向 agent_steps 中添加决策这一步记录

    后续轮：
        - agent_steps：此时append存入agent_step的数据只有："round"、"action"、"reason"、"route"、"query"
        - route
        - query
        - rewritten_query
        - hyde_answer
        - multi_queries

        如果LLM决策结论是拒答时，修改refused状态，同时answer设置成拒答的回答文案：
        - refused
        - answer
    """
    steps = list(state.get("agent_steps", []))  # 为啥还要list一下? 目的：复制一份
    current_route: QueryRoute = state.get("route", "original")
    current_query = state.get("query") or state["question"]

    # 第 1 轮：route_query 已经决定好了 route/query，无需再调 LLM
    if not steps:
        steps.append(
            {
                "round": 1,
                "action": "initial",
                "reason": "首轮检索沿用 route_query 决策",
                "route": current_route,
                "query": current_query,
            }
        )
        return {"agent_steps": steps}

    # 后续轮：
    decision = await get_agent_planner().plan(
        question=state.get("question", ""),
        current_route=current_route,
        current_query=current_query,
        previous_steps=steps,
    )

    update: RAGState = {}
    new_route = current_route
    new_query = current_query

    if decision.action == "rewrite_query" and decision.new_query:
        # action == "rewrite_query"，相当于走的还是original路由，LLM决策只是把query字段上的原问题文案改成了新的文案而已
        # 改 query 同时把 route 强制重置为 original，并把上一轮可能残留的 rewritten_query / hyde_answer / multi_queries 置为 None
        # 清空它们的主要作用是避免旧路由数据残留到 query_route SSE 载荷/落库 metadata 中
        new_query = decision.new_query
        new_route = "original"
        update["query"] = new_query
        update["route"] = new_route
        update["rewritten_query"] = None
        update["hyde_answer"] = None
        update["multi_queries"] = None

    elif decision.action == "switch_route" and decision.new_route:
        rewriter = get_query_rewriter()
        result = await rewriter.apply_route(
            question=state["question"],
            route=decision.new_route,
            multi_query_count=settings.multi_query_count,
        )

        new_route = result.route
        new_query = result.query
        update["route"] = new_route
        update["query"] = new_query
        update["rewritten_query"] = result.rewritten_query
        update["hyde_answer"] = result.hyde_answer
        update["multi_queries"] = result.multi_queries

    steps.append(
        {
            "round": len(steps) + 1,
            "action": decision.action,
            "reason": decision.reason,
            "route": new_route,
            "query": new_query,
        }
    )

    update["agent_steps"] = steps

    if decision.action == "refuse":
        update["refused"] = True
        update["answer"] = REFUSAL_ANSWER

    return update
