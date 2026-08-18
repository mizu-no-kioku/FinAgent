from typing import Annotated, Optional
from typing_extensions import TypedDict
from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage
from pydantic import BaseModel, Field


class PartyInfo(BaseModel):
    """合同/单据当事方信息。"""
    name:      str = Field(description="当事方名称")
    role:      str = Field(description="角色：甲方/乙方/收付款方等")
    id_number: str = Field(default="", description="统一社会信用代码/税号（可选）")


class ClauseItem(BaseModel):
    """关键条款。"""
    name:    str = Field(description="条款名称，如付款条款、违约责任")
    content: str = Field(description="条款原文")
    risk:    str = Field(default="", description="该条款涉及的合规风险（可选）")


class AmountItem(BaseModel):
    """金额信息。"""
    item:      str = Field(description="金额项目，如合同总价、税额")
    amount:    str = Field(description="金额原文")
    currency:  str = Field(default="", description="币种")
    tax_basis: str = Field(default="", description="含税/不含税口径")


class ComplianceDocument(BaseModel):
    """财务文本结构化提取结果（合同/发票/报销单据）。"""
    doc_type:       str = Field(default="", description="文本类型：合同/发票/报销单等")
    title:          str = Field(default="", description="标题/合同名称")
    parties:        list[PartyInfo] = Field(default_factory=list, description="当事方列表")
    amount_items:   list[AmountItem] = Field(default_factory=list, description="金额信息列表")
    start_date:     str = Field(default="", description="开始日期")
    end_date:       str = Field(default="", description="结束日期/有效期")
    clauses:        list[ClauseItem] = Field(default_factory=list, description="关键条款列表")
    tax_points:     list[str] = Field(default_factory=list, description="税务相关要点")
    risk_sentences: list[str] = Field(default_factory=list, description="风险相关条款原文")
    raw_text:       str = Field(default="", description="文本全文")


class DimensionScore(BaseModel):
    """单个合规风险维度的评分结果。"""
    dimension:   str       = Field(default="", description="维度名称（代码层覆盖，LLM 可留空）")
    score:       int       = Field(description="得分 0-100，分数越高越合规")
    weight:      float     = Field(default=0.0, description="权重（代码层覆盖）")
    issues:      list[str] = Field(default_factory=list, description="该维度问题列表")
    suggestions: list[str] = Field(default_factory=list, description="改进建议列表")


class RiskIssue(BaseModel):
    """单条风险问题。"""
    priority:    str = Field(description="优先级：high / medium / low")
    dimension:   str = Field(description="所属维度")
    description: str = Field(description="问题描述（1句话）")
    location:    str = Field(description="问题在文本中的定位，如：合同-第三条-第2句")
    suggestion:  str = Field(description="具体整改建议（可操作）")


class IssueList(BaseModel):
    """RiskIssue 列表的包装类。"""
    items: list[RiskIssue]


class ComplianceSummary(BaseModel):
    """财务文本合规审查结论。"""
    highlights:        list[str] = Field(description="2-3 条真实存在的合规优势")
    core_improvements: list[str] = Field(description="2-3 条最重要的改进方向")
    overall_comment:   str       = Field(description="1-2 句综合评语")
    disposition:       str       = Field(description="处置建议（1句话）")


class ComplianceState(TypedDict):
    """合规风险审查 Agent 完整 State。"""

    # ── 请求上下文 ──
    messages:       Annotated[list[BaseMessage], add_messages]
    student_id:     str
    tenant_id:      str
    review_id:      str        # compliance_reviews 表的 UUID
    doc_minio_path: str        # 对象存储路径（本地模式留空）
    doc_local_path: str        # 本地临时文件路径（真正用的）

    # ── 解析中间结果 ──
    raw_text:       str        # PDF/Word 全文
    page_count:     int        # 页数

    # ── 结构化提取结果 ──
    structured:     Optional[dict]

    # ── 多维风险评审结果 ──
    dimension_scores: list[dict]
    weighted_score:   float          # 综合风险分 0-100（分数越高风险越高）

    # ── 逐条风险诊断 ──
    issues:          list[dict]

    # ── 整体结论 ──
    summary:         Optional[dict]

    # ── 降级标记 ──
    fallback_used:    bool
    structured_output: Optional[dict]
