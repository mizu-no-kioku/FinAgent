# backend/agents/compliance/nodes.py

import asyncio
import json
import os

from sqlalchemy import text
from langchain_core.messages import HumanMessage, SystemMessage

from backend.dependencies import AsyncSessionLocal
from backend.agents.compliance.state import (
    ComplianceState,
    ComplianceDocument,
    DimensionScore,
    IssueList,
    ComplianceSummary,
)
from backend.agents.compliance.prompts import (
    SYSTEM_PROMPT,
    EXTRACT_STRUCTURED_PROMPT,
    DIMENSION_REVIEW_PROMPTS,
    DIAGNOSE_ISSUES_PROMPT,
    GENERATE_SUMMARY_PROMPT,
    DIAGNOSE_THINK_PROMPT,
)
from backend.core.llm_factory import get_structured_llm, get_llm
from backend.core.logger import get_logger

logger = get_logger(__name__)


async def upload_to_minio_node(state: ComplianceState) -> dict:
    """文件已在本地临时路径，无需上传对象存储，直接跳过。"""
    logger.info("upload_to_minio.skip", review_id=state["review_id"], reason="local_mode")
    return {}


async def download_doc_node(state: ComplianceState) -> dict:
    """文件已在 doc_local_path，无需从对象存储下载，直接跳过。"""
    logger.info("download_doc.skip", review_id=state["review_id"], reason="local_file_exists")
    return {}


def _sync_extract_text(doc_path: str) -> dict:
    """同步提取 PDF / Word 文本（在线程池中运行）。"""
    ext = os.path.splitext(doc_path)[1].lower()
    page_count = 0
    if ext == ".pdf":
        import fitz
        doc = fitz.open(doc_path)
        page_count = len(doc)
        text_parts = [page.get_text() for page in doc]
        doc.close()
        raw_text = "\n\n---PAGE BREAK---\n\n".join(text_parts)
    elif ext in (".docx", ".doc"):
        from docx import Document
        doc = Document(doc_path)
        page_count = 1
        raw_text = "\n".join(p.text for p in doc.paragraphs)
    else:
        raise ValueError(f"不支持的文件类型：{ext}（仅支持 PDF / Word）")
    return {"raw_text": raw_text, "page_count": page_count}


async def extract_text_node(state: ComplianceState) -> dict:
    """异步节点：用线程池跑同步的文本解析，避免阻塞事件循环。"""
    doc_path = state["doc_local_path"]
    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(None, _sync_extract_text, doc_path)
        raw_text   = result["raw_text"]
        page_count = result["page_count"]
        if len(raw_text.strip()) < 100:
            logger.warning("extract_text.text_too_short", text_length=len(raw_text.strip()))
        logger.info("extract_text.done", page_count=page_count, text_length=len(raw_text))
        return {"raw_text": raw_text, "page_count": page_count}
    except Exception as e:
        logger.error("extract_text.failed", error=str(e))
        raise


async def extract_structured_node(state: ComplianceState) -> dict:
    """用 LLM Function Calling 把原始文本提取成结构化财务文本信息。"""
    raw_text = state["raw_text"]
    text_for_llm = raw_text[:4000] if len(raw_text) > 4000 else raw_text
    prompt = EXTRACT_STRUCTURED_PROMPT.format(resume_text=text_for_llm)
    structured_llm = get_structured_llm("compliance", ComplianceDocument)

    structured_dict = None
    for attempt in range(2):
        try:
            result = await structured_llm.ainvoke([
                SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(content=prompt),
            ])
            if result is None:
                raise ValueError("structured output returned None")
            structured_dict = result.model_dump()
            break
        except Exception as e:
            if attempt == 0:
                logger.warning("extract_structured.retry", error=str(e))
                await asyncio.sleep(1)
            else:
                logger.warning("extract_structured.failed", error=str(e))

    if structured_dict is None:
        structured_dict = ComplianceDocument(title="未能提取").model_dump()

    logger.info("extract_structured.done",
                title=structured_dict.get("title", ""),
                clauses_count=len(structured_dict.get("clauses", [])))
    return {"structured": structured_dict}


SIX_DIMENSIONS = [
    {"key": "clause_completeness", "name": "条款完整性",   "weight": 0.25,
     "focus": "关键条款是否齐全，权利义务是否清晰"},
    {"key": "regulatory_match",    "name": "法规符合性",   "weight": 0.25,
     "focus": "与财税法规、会计准则、监管要求的一致性"},
    {"key": "amount_consistency",  "name": "金额一致性",   "weight": 0.20,
     "focus": "金额、税率、含税口径是否一致，是否与单据匹配"},
    {"key": "risk_coverage",       "name": "风险覆盖",     "weight": 0.15,
     "focus": "违约责任、税务承担、争议解决等风险条款是否完整可执行"},
    {"key": "expression",          "name": "表述规范性",   "weight": 0.10,
     "focus": "表述是否严谨无歧义，金额大小写一致，条款逻辑清晰"},
    {"key": "authenticity",        "name": "资料一致性",   "weight": 0.05,
     "focus": "信息是否自洽、与业务逻辑一致，是否存疑"},
]


async def run_six_dimensions_node(state: ComplianceState) -> dict:
    """六维度并行评审：同时发 6 个 LLM 请求，各自独立评分。"""
    raw_text   = state["raw_text"]
    structured = state.get("structured") or {}
    structured_summary = _build_structured_summary(structured)

    async def review_one_dimension(dim: dict) -> dict:
        prompt_template = DIMENSION_REVIEW_PROMPTS.get(dim["key"], "")
        if not prompt_template:
            return _empty_dimension_score(dim)
        prompt = prompt_template.format(
            resume_text=raw_text[:3000],
            structured_summary=structured_summary,
            focus=dim["focus"],
        )
        for attempt in range(2):
            try:
                structured_llm = get_structured_llm("compliance", DimensionScore)
                result: DimensionScore = await structured_llm.ainvoke([
                    SystemMessage(content=SYSTEM_PROMPT),
                    HumanMessage(content=prompt),
                ])
                d = result.model_dump()
                d["dimension"] = dim["name"]
                d["weight"]    = dim["weight"]
                d["key"]       = dim["key"]
                return d
            except Exception as e:
                if attempt == 0:
                    logger.warning("six_dimensions.dimension_retry", dimension=dim["name"], error=str(e))
                    await asyncio.sleep(1)
                else:
                    logger.warning("six_dimensions.dimension_failed", dimension=dim["name"], error=str(e))
                    return _empty_dimension_score(dim)

    tasks = [review_one_dimension(dim) for dim in SIX_DIMENSIONS]
    dimension_scores = await asyncio.gather(*tasks)

    compliance_score = sum(d["score"] * d["weight"] for d in dimension_scores)
    # 综合风险分：0-100，分数越高风险越高
    weighted_score = round(100 - compliance_score, 2)

    logger.info("six_dimensions.done",
                risk_score=weighted_score,
                scores={d["key"]: d["score"] for d in dimension_scores})
    return {
        "dimension_scores": list(dimension_scores),
        "weighted_score":   weighted_score,
    }


def _build_structured_summary(structured: dict) -> str:
    lines = []
    if structured.get("title"):
        lines.append(f"文本标题：{structured['title']}")
    if structured.get("doc_type"):
        lines.append(f"文本类型：{structured['doc_type']}")
    if structured.get("parties"):
        party_names = [f"{p.get('role', '')}：{p.get('name', '')}" for p in structured["parties"]]
        lines.append(f"当事方：{'；'.join(party_names)}")
    if structured.get("amount_items"):
        amounts = [f"{a.get('item', '')}={a.get('amount', '')}" for a in structured["amount_items"]]
        lines.append(f"金额信息：{'；'.join(amounts[:5])}")
    if structured.get("start_date") or structured.get("end_date"):
        lines.append(f"期限：{structured.get('start_date', '')} - {structured.get('end_date', '')}")
    if structured.get("clauses"):
        lines.append(f"关键条款：{len(structured['clauses'])} 条")
    if structured.get("tax_points"):
        lines.append(f"税务要点：{'；'.join(structured['tax_points'][:3])}")
    return "\n".join(lines) if lines else "（结构化提取失败，请基于原文评审）"


def _empty_dimension_score(dim: dict) -> dict:
    return {
        "key":         dim["key"],
        "dimension":   dim["name"],
        "score":       50,
        "weight":      dim["weight"],
        "issues":      ["该维度评审失败，建议人工复核"],
        "suggestions": [],
    }


async def diagnose_issues_node(state: ComplianceState) -> dict:
    """汇总各维度问题，Think 前置推理后生成带优先级的风险诊断清单。"""
    dimension_scores = state.get("dimension_scores", [])
    raw_text         = state["raw_text"]
    structured       = state.get("structured") or {}

    all_raw_issues = []
    for dim in dimension_scores:
        for issue_text in dim.get("issues", []):
            all_raw_issues.append(f"[{dim['dimension']}] {issue_text}")
    raw_issues_text = "\n".join(f"- {i}" for i in all_raw_issues) or "（暂无）"

    reasoning_trace = ""
    try:
        dimension_scores_summary = "\n".join(
            f"- {d['dimension']}：{d['score']}分 — 问题：{', '.join(d.get('issues', [])[:2])}"
            for d in dimension_scores
        )
        think_prompt = DIAGNOSE_THINK_PROMPT.format(
            dimension_scores_summary=dimension_scores_summary,
            raw_issues=raw_issues_text,
        )
        think_llm = get_llm("compliance", temperature=0)
        think_resp = await think_llm.ainvoke([HumanMessage(content=think_prompt)])
        reasoning_trace = (
            think_resp.text if hasattr(think_resp, "text") and not callable(think_resp.text)
            else str(think_resp.content)
        ).strip()
    except Exception as e:
        logger.warning("diagnose_think.failed", error=str(e))

    think_context = f"\n\n【诊断前宏观分析】\n{reasoning_trace}" if reasoning_trace else ""
    prompt = DIAGNOSE_ISSUES_PROMPT.format(
        resume_text=raw_text[:3000],
        structured_summary=_build_structured_summary(structured),
        raw_issues=raw_issues_text,
    ) + think_context

    try:
        structured_llm = get_structured_llm("compliance", IssueList)
        result: IssueList = await structured_llm.ainvoke([
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ])
        issues = [item.model_dump() for item in result.items]
    except Exception as e:
        logger.warning("diagnose_issues.failed", error=str(e))
        issues = [
            {"priority": "medium", "dimension": dim["dimension"], "description": issue,
             "location": "文本全文", "suggestion": "请参考审查建议整改"}
            for dim in dimension_scores
            for issue in dim.get("issues", [])
        ]

    priority_order = {"high": 0, "medium": 1, "low": 2}
    issues.sort(key=lambda x: priority_order.get(x.get("priority", "low"), 2))
    logger.info("diagnose_issues.done",
                total=len(issues),
                high=sum(1 for i in issues if i.get("priority") == "high"))
    return {"issues": issues}


async def generate_summary_node(state: ComplianceState) -> dict:
    """综合结构化信息、各维度评分、问题清单，生成合规审查结论。"""
    structured       = state.get("structured") or {}
    dimension_scores = state.get("dimension_scores", [])
    issues           = state.get("issues", [])
    weighted_score   = state.get("weighted_score", 0.0)

    high_issues = [i["description"] for i in issues if i.get("priority") == "high"][:5]
    high_issues_text = "\n".join(f"- {i}" for i in high_issues) or "（无高优先级问题）"
    scores_text = "\n".join(
        f"- {d['dimension']}：{d['score']}分（权重{int(d['weight'] * 100)}%）"
        for d in dimension_scores
    )
    prompt = GENERATE_SUMMARY_PROMPT.format(
        structured_summary=_build_structured_summary(structured),
        scores_summary=scores_text,
        weighted_score=round(weighted_score, 1),
        high_issues=high_issues_text,
        review_scope=structured.get("doc_type", "财务文本合规审查"),
    )

    structured_llm = get_structured_llm("compliance", ComplianceSummary)
    summary_dict = None
    for attempt in range(2):
        try:
            result = await structured_llm.ainvoke([
                SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(content=prompt),
            ])
            if result is None:
                raise ValueError("structured output returned None")
            summary_dict = result.model_dump()
            break
        except Exception as e:
            if attempt == 0:
                logger.warning("generate_summary.retry", error=str(e))
                await asyncio.sleep(1)
            else:
                logger.warning("generate_summary.failed", error=str(e))

    if summary_dict is None:
        summary_dict = {
            "highlights":        ["财务文本已完整提交审查"],
            "core_improvements": high_issues[:2] if high_issues else ["请参考各维度建议整改"],
            "overall_comment":   f"综合风险分 {round(weighted_score, 1)} 分，请参考各维度详细反馈。",
            "disposition":       "建议人工复核后决定是否放行",
        }

    logger.info("generate_summary.done", highlights_count=len(summary_dict.get("highlights", [])))
    return {"summary": summary_dict}


async def save_results_node(state: ComplianceState) -> dict:
    """把完整结果写入 compliance_reviews（JSONB 字段），清理临时文件。"""
    review_id = state["review_id"]
    structured_output = {
        "review_id": review_id, "student_id": state["student_id"],
        "structured": state.get("structured"),
        "weighted_score": state.get("weighted_score", 0),
        "dimension_scores": state.get("dimension_scores", []),
        "issues": state.get("issues", []),
        "summary": state.get("summary"),
    }

    async with AsyncSessionLocal() as session:
        try:
            await session.execute(
                text("""
                     UPDATE compliance_reviews
                     SET structured_data = :structured_data,
                         scores          = :scores,
                         issues          = :issues,
                         summary         = :summary,
                         status          = 'done',
                         updated_at      = NOW()
                     WHERE id = :review_id
                     """),
                {
                    "structured_data": json.dumps(state.get("structured"), ensure_ascii=False),
                    "scores": json.dumps(
                        {"dimension_scores": state.get("dimension_scores", []),
                         "weighted_score": state.get("weighted_score", 0)},
                        ensure_ascii=False),
                    "issues": json.dumps(state.get("issues", []), ensure_ascii=False),
                    "summary": json.dumps(state.get("summary"), ensure_ascii=False),
                    "review_id": review_id,
                },
            )
            await session.commit()
            logger.info("save_results.db_written", review_id=review_id)
        except Exception as e:
            await session.rollback()
            logger.error("save_results.db_failed", error=str(e))
            raise

    local_path = state.get("doc_local_path", "")
    if local_path and os.path.exists(local_path):
        os.remove(local_path)
        logger.info("save_results.tmp_cleaned", path=local_path)

    return {"fallback_used": False, "structured_output": structured_output}
