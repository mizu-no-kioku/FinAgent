from typing import Annotated, Optional
from typing_extensions import TypedDict
from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage
from pydantic import BaseModel


class RuleResult(BaseModel):
    """单个核验规则的检查结果"""
    rule_id:    str
    rule_desc:  str
    rule_score: int
    passed:     bool
    evidence:   str   # passed=True 时填数据中对应原文/金额
    missing:    str   # passed=False 时填未通过原因


class DataCheckResult(BaseModel):
    """数据核验结果（LLM 结构化输出）"""
    item_id:         str
    extracted_value: str
    total_score:     int
    full_score:      int
    confidence:      float       # [0, 1]，低于 0.7 时标记需人工复核
    rule_results:    list[RuleResult]
    overall_comment: str


class RiskPoint(BaseModel):
    """单个风险点"""
    tag:          str            # 风险域标签，如 "收入确认"、"资金往来"
    wrong_count:  int
    total_count:  int
    item_nos: list[int]      # 涉及的检查项序号列表
    suggestion:   str            # 复核/整改建议


class RiskPointsReport(BaseModel):
    """风险点归纳报告（LLM 结构化输出）"""
    risk_points:     list[RiskPoint]
    overall_summary: str         # 整体评价，不超过50字


class ReviewerDecision(BaseModel):
    """复核人确认决策（interrupt 恢复时传入）"""
    action:        str           # "approve" / "modify"
    modifications: list[dict]    # [{item_id, new_score, comment}, ...]
    reviewer_id:   str


class VerificationState(TypedDict):
    """财务数据核验 Agent 完整 State"""

    # ── 请求上下文 ──────────────────────────────────────────────
    messages:        Annotated[list[BaseMessage], add_messages]
    student_id:      str
    tenant_id:       str
    session_id:      str
    project_id:      str         # 核验项目 ID（verification_projects 表）
    job_id:          str         # 核验任务 ID（verification_jobs 表）
    file_path:       str         # 上传的财务数据文件本地临时路径

    # ── 解析结果 ───────────────────────────────────────────────
    extracted_rows:  list[dict]  # 解析出的数据行（表头 + 值）
    extracted_text:  str         # 解析出的文本/表格摘要
    parsed_items:    list[dict]  # 合并 DB 检查项后的完整列表

    # ── 三轨核验结果 ────────────────────────────────────────────
    rule_results:    list[dict]  # 规则校验/勾稽检查结果
    llm_results:     list[dict]  # LLM 推理核验结果
    anomaly_results: list[dict]  # 异常波动识别结果

    # ── 汇总预核验结果 ─────────────────────────────────────────
    pre_review_summary: dict

    # ── 风险点分析 ─────────────────────────────────────────────
    risk_points:         list[dict]
    risk_summary:        str

    # ── Human-in-the-Loop ──────────────────────────────────────
    reviewer_notified:  bool
    reviewer_decision:  Optional[dict]

    # ── 最终结果 ───────────────────────────────────────────────
    final_results:     list[dict]
    published:         bool

    # ── 降级标记 ───────────────────────────────────────────────
    fallback_used:     bool
    structured_output: Optional[dict]
