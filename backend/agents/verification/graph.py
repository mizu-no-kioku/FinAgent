from langgraph.graph import StateGraph, START, END

from backend.agents.verification.state import VerificationState
from backend.agents.verification.nodes import (
    parse_finance_file_node,
    load_check_items_node,
    run_check_tracks_node,
    aggregate_results_node,
    analyze_risk_points_node,
    notify_reviewer_node,
    reviewer_review_node,
    apply_reviewer_decision_node,
    publish_results_node,
)
from backend.core.memory import get_memory_saver


def build_verification_graph():
    """
    构建并编译财务数据核验 Agent 的 LangGraph 状态图。

    执行链路（线性）：
        parse_finance_file → load_check_items → run_check_tracks
        → aggregate_results → analyze_risk_points
        → notify_reviewer → reviewer_review [interrupt]
        → apply_reviewer_decision → publish_results → END
    """
    builder = StateGraph(VerificationState)

    # ── 注册节点 ──────────────────────────────────────────────
    builder.add_node("parse_finance_file",      parse_finance_file_node)
    builder.add_node("load_check_items",        load_check_items_node)
    builder.add_node("run_check_tracks",        run_check_tracks_node)
    builder.add_node("aggregate_results",       aggregate_results_node)
    builder.add_node("analyze_risk_points",     analyze_risk_points_node)
    builder.add_node("notify_reviewer",         notify_reviewer_node)
    builder.add_node("reviewer_review",         reviewer_review_node)
    builder.add_node("apply_reviewer_decision", apply_reviewer_decision_node)
    builder.add_node("publish_results",         publish_results_node)

    # ── 固定边（线性链）──────────────────────────────────────
    builder.add_edge(START,                       "parse_finance_file")
    builder.add_edge("parse_finance_file",        "load_check_items")
    builder.add_edge("load_check_items",          "run_check_tracks")
    builder.add_edge("run_check_tracks",          "aggregate_results")
    builder.add_edge("aggregate_results",         "analyze_risk_points")
    builder.add_edge("analyze_risk_points",       "notify_reviewer")
    builder.add_edge("notify_reviewer",           "reviewer_review")
    builder.add_edge("reviewer_review",           "apply_reviewer_decision")
    builder.add_edge("apply_reviewer_decision",   "publish_results")
    builder.add_edge("publish_results",           END)

    # ── 编译，绑定 MemorySaver ────────────────────────────────
    checkpointer = get_memory_saver("verification")
    return builder.compile(checkpointer=checkpointer)
