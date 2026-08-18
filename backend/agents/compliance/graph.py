from langgraph.graph import StateGraph, START, END

from backend.agents.compliance.state import ComplianceState
from backend.agents.compliance.nodes import (
    upload_to_minio_node,
    download_doc_node,
    extract_text_node,
    extract_structured_node,
    run_six_dimensions_node,
    diagnose_issues_node,
    generate_summary_node,
    save_results_node,
)


def build_compliance_graph():
    """构建并编译合规风险审查 Agent 的状态图。
    无分支、无 interrupt、无 checkpointer（一次性任务），六维度并行是性能关键路径。"""
    builder = StateGraph(ComplianceState)

    builder.add_node("upload_to_minio",    upload_to_minio_node)
    builder.add_node("download_doc",       download_doc_node)
    builder.add_node("extract_text",       extract_text_node)
    builder.add_node("extract_structured", extract_structured_node)
    builder.add_node("run_six_dimensions", run_six_dimensions_node)
    builder.add_node("diagnose_issues",    diagnose_issues_node)
    builder.add_node("generate_summary",   generate_summary_node)
    builder.add_node("save_results",       save_results_node)

    builder.add_edge(START,                 "upload_to_minio")
    builder.add_edge("upload_to_minio",     "download_doc")
    builder.add_edge("download_doc",        "extract_text")
    builder.add_edge("extract_text",        "extract_structured")
    builder.add_edge("extract_structured",  "run_six_dimensions")
    builder.add_edge("run_six_dimensions",  "diagnose_issues")
    builder.add_edge("diagnose_issues",     "generate_summary")
    builder.add_edge("generate_summary",    "save_results")
    builder.add_edge("save_results",        END)

    return builder.compile()
