from typing import Annotated, Optional
from typing_extensions import TypedDict
from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage
from pydantic import BaseModel, Field
from enum import Enum


class DiligenceStage(str, Enum):
    """智能尽调的五个阶段。"""
    DATA_COLLECTION = "data_collection"   # 数据采集：邀请介绍基本情况
    INDICATOR_CHECK = "indicator_check"   # 财务指标核验
    RISK_SCAN       = "risk_scan"         # 风险扫描
    EXTERNAL_CHECK  = "external_check"    # 外部信息核验
    REPORT_READY    = "report_ready"      # 终态：触发报告生成


class AnswerQuality(str, Enum):
    """财务人员单次回答的质量标签。"""
    EXCELLENT = "excellent"   # 信息充分：有具体数据/指标/量化
    ADEQUATE  = "adequate"    # 基本可核：方向对但信息不完整
    WEAK      = "weak"        # 信息不足：方向偏或太表面
    NO_ANSWER = "no_answer"   # 未作答


class DimensionEval(BaseModel):
    """单个尽调维度的评估结果"""
    dimension:  str       = Field(description="评估维度名称")
    score:      int       = Field(description="得分 0-100")
    comment:    str       = Field(description="1-2句评语")
    highlights: list[str] = Field(default_factory=list, description="积极信息")
    weaknesses: list[str] = Field(default_factory=list, description="风险点/不足")


class DiligenceReport(BaseModel):
    """尽调评估报告"""
    dimensions:           list[DimensionEval]
    financial_health_score: int = Field(description="财务健康综合得分 0-100（加权平均）")
    strengths:            list[str] = Field(description="2-3条积极信息")
    risk_points:          list[str] = Field(description="2-4条最重要风险点")
    overall_comment:      str       = Field(description="2-3句综合评语")
    recommended_actions:  list[str] = Field(description="3-5条后续核验/处置建议")
    conclusion:           str       = Field(description="一句话尽调结论")


class DiligenceState(TypedDict):
    """智能尽调 Agent 完整 State（跨轮由 MemorySaver 持久化）"""

    # ── 请求上下文 ─────────────────────────────────────────────
    messages:           Annotated[list[BaseMessage], add_messages]
    student_id:         str
    tenant_id:          str
    session_id:         str
    target_scope:       str           # 尽调范围/目标公司

    # ── 联动数据（从合规审查结果读取，可为空）──────────────
    compliance_review_id: Optional[str]
    source_topics:      list[dict]    # 来源文档主题列表（当事方/金额/条款摘要）
    source_summary:     str           # 来源文本摘要

    # ── 阶段控制 ───────────────────────────────────────────────
    current_stage:      str
    stage_turn_count:   int
    total_turn_count:   int
    max_turns:          int

    # ── 核验问题管理 ───────────────────────────────────────────
    checkpoint_bank:    list[dict]    # 每项 {id, content, difficulty, tags, asked}
    current_checkpoint: Optional[dict]
    topics_asked:       list[str]     # 已核验主题

    # ── 回答质量追踪 ───────────────────────────────────────────
    last_answer_quality: str
    followup_count:      int

    # ── 记忆管理 ───────────────────────────────────────────────
    existing_summary:    Optional[str]
    should_summarize:    bool

    # ── 评估结果 ───────────────────────────────────────────────
    report:              Optional[dict]

    # ── 降级标记 ────────────────────────────────────────────────
    fallback_used:       bool
    structured_output:   Optional[dict]
