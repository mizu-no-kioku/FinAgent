# backend/agents/verification/nodes.py

import asyncio
import csv
import json
import os
import uuid
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import interrupt
from sqlalchemy import text

from backend.agents.verification.state import (
    VerificationState,
    DataCheckResult,
    RiskPointsReport,
)
from backend.agents.verification.prompts import (
    SYSTEM_PROMPT,
    RULE_CHECK_PROMPT,
    RULE_THINK_PROMPT,
    ANOMALY_REVIEW_PROMPT,
    RISK_POINTS_ANALYSIS_PROMPT,
)
from backend.core.llm_factory import get_llm, get_structured_llm
from backend.core.logger import get_logger
from backend.dependencies import AsyncSessionLocal

logger = get_logger(__name__)


def _get_message_content(msg) -> str:
    """统一获取消息文本内容（兼容 text 属性和 content 属性）"""
    if hasattr(msg, "text") and not callable(getattr(msg, "text", None)):
        return msg.text
    if isinstance(msg.content, str):
        return msg.content
    return str(msg.content)


# ──────────────────────────────────────────────────────────────
# 节点1：parse_finance_file — 解析 Excel / CSV / PDF 财务数据
# ──────────────────────────────────────────────────────────────

def _sync_parse_finance_file(file_path: str) -> tuple[list[dict], str]:
    """同步解析财务数据文件（在线程池中运行，避免阻塞事件循环）。"""
    ext = os.path.splitext(file_path)[1].lower()
    rows: list[dict] = []
    raw_text = ""

    if ext in (".xlsx", ".xls"):
        try:
            from openpyxl import load_workbook
            wb = load_workbook(file_path, read_only=True, data_only=True)
            ws = wb.active
            sheet_rows = list(ws.iter_rows(values_only=True))
            wb.close()
            if sheet_rows:
                headers = [str(h).strip() if h is not None else f"col_{i}"
                           for i, h in enumerate(sheet_rows[0])]
                rows = [
                    {headers[i]: ("" if v is None else v) for i, v in enumerate(r)}
                    for r in sheet_rows[1:]
                ]
        except Exception as e:
            logger.warning("parse_finance_file.openpyxl_failed", error=str(e))

    elif ext == ".csv":
        try:
            with open(file_path, "r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                rows = [dict(r) for r in reader]
        except Exception as e:
            logger.warning("parse_finance_file.csv_failed", error=str(e))

    elif ext == ".pdf":
        try:
            import fitz
            doc = fitz.open(file_path)
            for page in doc:
                raw_text += page.get_text()
            doc.close()
        except Exception as e:
            logger.warning("parse_finance_file.pdf_failed", error=str(e))
    else:
        raise ValueError(f"不支持的文件类型：{ext}（仅支持 .xlsx / .xls / .csv / .pdf）")

    # 生成可读摘要（供 LLM 核验）
    if rows:
        headers = list(rows[0].keys()) if rows else []
        head_lines = [" | ".join(str(v) for v in headers)]
        for r in rows[:200]:
            head_lines.append(" | ".join(str(r.get(h, "")) for h in headers))
        raw_text = "\n".join(head_lines)

    return rows, raw_text


async def parse_finance_file_node(state: VerificationState) -> dict:
    """解析上传的财务数据文件，提取数据行与文本摘要。"""
    file_path = state["file_path"]
    try:
        loop = asyncio.get_running_loop()
        rows, raw_text = await loop.run_in_executor(
            None, _sync_parse_finance_file, file_path
        )
        logger.info(
            "parse_finance_file.done",
            file=file_path,
            rows=len(rows),
            text_length=len(raw_text),
        )
        return {"extracted_rows": rows, "extracted_text": raw_text}
    except Exception as e:
        logger.error("parse_finance_file.failed", error=str(e), file=file_path)
        # 解析失败时降级为空数据，后续检查项全部标记需人工复核
        return {"extracted_rows": [], "extracted_text": ""}


# ──────────────────────────────────────────────────────────────
# 节点2：load_check_items — 加载核验项目检查项
# ──────────────────────────────────────────────────────────────

async def load_check_items_node(state: VerificationState) -> dict:
    """从数据库加载核验项目的检查项，与解析数据合并。"""
    project_id = state["project_id"]
    parsed_by_no: dict[int, dict] = {
        int(p.get("item_no", 0)): p for p in state.get("parsed_items", [])
    }
    extracted_text = state.get("extracted_text", "")

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT id, item_no, item_type, content, expected_value, score, risk_tag
                FROM verification_items
                WHERE project_id = :project_id
                ORDER BY item_no
            """),
            {"project_id": project_id},
        )
        items = result.mappings().all()

        item_ids = [str(i["id"]) for i in items]
        rules_by_item: dict[str, list[dict]] = {}
        if item_ids:
            param_names = [f":qid_{i}" for i in range(len(item_ids))]
            qid_params = {f"qid_{i}": qid for i, qid in enumerate(item_ids)}
            sp_result = await session.execute(
                text(f"""
                    SELECT id, item_id, rule_desc, rule_score
                    FROM verification_point_rules
                    WHERE item_id IN ({", ".join(param_names)})
                      AND is_active = TRUE
                    ORDER BY item_id, id
                """),
                qid_params,
            )
            for sp in sp_result.mappings().all():
                rules_by_item.setdefault(str(sp["item_id"]), []).append({
                    "id":    str(sp["id"]),
                    "desc":  sp["rule_desc"],
                    "score": sp["rule_score"],
                })

    merged_items = []
    for item in items:
        item_id = str(item["id"])
        merged_items.append({
            "item_id":        item_id,
            "item_no":        item["item_no"],
            "item_type":      item["item_type"],
            "content":        item["content"],
            "expected_value": item["expected_value"] or "",
            "check_rules":    rules_by_item.get(item_id, []),
            "full_score":     item["score"],
            "risk_tag":       item["risk_tag"] or "",
            "extracted_value": extracted_text[:4000],
        })

    logger.info(
        "load_check_items.done",
        project_id=project_id,
        total_items=len(merged_items),
    )
    return {"parsed_items": merged_items}


# ──────────────────────────────────────────────────────────────
# 第一轨：规则校验 / 勾稽关系检查
# ──────────────────────────────────────────────────────────────

def _column_rows(rows: list[dict]) -> list[str]:
    """收集数值列名（用于规则检查）。"""
    if not rows:
        return []
    numeric_cols = []
    for header in rows[0].keys():
        values = [r.get(header) for r in rows[:20]]
        numeric = sum(
            1 for v in values
            if isinstance(v, (int, float)) or (isinstance(v, str) and _is_number(v))
        )
        if numeric >= max(1, len(values) // 2):
            numeric_cols.append(header)
    return numeric_cols


def _is_number(v: Any) -> bool:
    try:
        float(str(v).replace(",", ""))
        return True
    except (TypeError, ValueError):
        return False


def _to_number(v: Any) -> float | None:
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _run_generic_rules(rows: list[dict]) -> list[dict]:
    """对解析出的数据执行通用规则检查。"""
    rules: list[dict] = []
    if not rows:
        return [{
            "rule_id": "no_data", "rule_desc": "未提取到有效数据",
            "rule_score": 1, "passed": False,
            "evidence": "", "missing": "上传文件为空或解析失败",
        }]

    # 1. 空值检查
    empty_cells = []
    headers = list(rows[0].keys())
    for idx, r in enumerate(rows[:100]):
        if any(("合计" in str(v)) or ("总计" in str(v)) for v in r.values()):
            continue
        for h in headers[:10]:
            if r.get(h) in (None, ""):
                empty_cells.append(f"第{idx + 2}行[{h}]")
                break
    rules.append({
        "rule_id": "missing_value", "rule_desc": "关键字段空值检查",
        "rule_score": 1, "passed": not empty_cells,
        "evidence": "、".join(empty_cells[:5]) if empty_cells else "关键字段均非空",
        "missing": "存在空值字段" if empty_cells else "",
    })

    # 2. 负数金额检查
    negative_hits = []
    for header in _column_rows(rows):
        if any("金额" in header or "余额" in header or "收入" in header or "支出" in header for header in [header]):
            for idx, r in enumerate(rows[:100]):
                num = _to_number(r.get(header))
                if num is not None and num < 0:
                    negative_hits.append(f"第{idx + 2}行[{header}]={num}")
    rules.append({
        "rule_id": "negative_amount", "rule_desc": "金额字段负数检查",
        "rule_score": 1, "passed": not negative_hits,
        "evidence": "、".join(negative_hits[:5]) if negative_hits else "未发现异常负数金额",
        "missing": "存在负数金额" if negative_hits else "",
    })

    # 3. 重复记录检查（按前两列组合）
    dup_hits = []
    seen: set[tuple] = set()
    key_headers = headers[:2]
    for idx, r in enumerate(rows[:500]):
        key = tuple(str(r.get(h, "")) for h in key_headers)
        if key in seen and key != ("", ""):
            dup_hits.append(f"第{idx + 2}行重复")
        seen.add(key)
    rules.append({
        "rule_id": "duplicate_record", "rule_desc": "重复记录检查",
        "rule_score": 1, "passed": not dup_hits,
        "evidence": "、".join(dup_hits[:5]) if dup_hits else "未发现重复记录",
        "missing": "存在重复记录" if dup_hits else "",
    })

    # 4. 勾稽合计检查：若存在"合计/总计"行，则与明细加总比较
    sum_hits = []
    total_rows = [
        idx for idx, r in enumerate(rows)
        if any(("合计" in str(v)) or ("总计" in str(v)) for v in r.values())
    ]
    detail_rows = [idx for idx, r in enumerate(rows) if idx not in total_rows]
    if total_rows and detail_rows:
        for tidx in total_rows:
            for num_header in _column_rows(rows):
                if "余额" in num_header or "结余" in num_header or "期末" in num_header:
                    continue
                declared = _to_number(rows[tidx].get(num_header))
                if declared is None:
                    continue
                computed = sum(
                    _to_number(rows[i].get(num_header)) or 0 for i in detail_rows
                )
                if abs(declared - computed) > 0.01:
                    sum_hits.append(
                        f"[{num_header}] 合计={declared}，明细加总={computed}"
                    )
    rules.append({
        "rule_id": "reconciliation", "rule_desc": "勾稽关系（合计与明细加总）检查",
        "rule_score": 1, "passed": not sum_hits,
        "evidence": "、".join(sum_hits[:5]) if sum_hits else "合计与明细加总一致",
        "missing": "勾稽关系不一致" if sum_hits else "",
    })

    return rules


async def _run_rule_track(items: list[dict], rows: list[dict]) -> list[dict]:
    """规则校验轨：对 rule_check 类型检查项执行确定性规则。"""
    results = []
    for item in items:
        rules = _run_generic_rules(rows)
        passed_count = sum(1 for r in rules if r["passed"])
        full_score = item["full_score"] or len(rules)
        score = round(full_score * passed_count / max(len(rules), 1))
        needs_review = any(not r["passed"] for r in rules)
        results.append({
            "item_id":        item["item_id"],
            "item_no":        item["item_no"],
            "item_type":      "rule_check",
            "risk_tag":       item.get("risk_tag", ""),
            "content":        item.get("content", ""),
            "extracted_value": item.get("extracted_value", ""),
            "score":          score,
            "full_score":     full_score,
            "needs_review":   needs_review,
            "confidence":     1.0 if not needs_review else 0.5,
            "ai_feedback":    "通过规则校验" if not needs_review else "存在规则未通过项，需人工复核",
            "rule_results":   rules,
        })
    return results


# ──────────────────────────────────────────────────────────────
# 第二轨：LLM 推理核验
# ──────────────────────────────────────────────────────────────

async def _review_one_llm(item: dict) -> dict:
    """对单个数据项执行 LLM 推理核验。"""
    rules_text = "\n".join([
        f"  {i + 1}. [{r['score']}分] {r['desc']}"
        for i, r in enumerate(item.get("check_rules", []))
    ]) or "  （无预设规则，请综合判断）"

    extracted_value = item.get("extracted_value") or "（未提取到数据）"

    reasoning_trace = ""
    try:
        think_prompt = RULE_THINK_PROMPT.format(
            item_content=item["content"],
            check_rules=rules_text,
            extracted_value=extracted_value,
        )
        think_llm = get_llm("verification_llm", temperature=0)
        think_resp = await think_llm.ainvoke([HumanMessage(content=think_prompt)])
        reasoning_trace = _get_message_content(think_resp).strip()
    except Exception as e:
        logger.warning("verification_think.failed", error=str(e))

    think_context = (
        f"\n\n【核验前分析】\n{reasoning_trace}" if reasoning_trace else ""
    )
    review_prompt = RULE_CHECK_PROMPT.format(
        item_content=item["content"],
        check_rules=rules_text,
        full_score=item["full_score"],
        extracted_value=extracted_value,
    ) + think_context

    structured_llm = get_structured_llm("verification_llm", DataCheckResult)
    result: DataCheckResult = await structured_llm.ainvoke([
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=review_prompt),
    ])

    return {
        "item_id":        item["item_id"],
        "item_no":        item["item_no"],
        "item_type":      "reasoning",
        "risk_tag":       item.get("risk_tag", ""),
        "content":        item.get("content", ""),
        "extracted_value": extracted_value,
        "score":          result.total_score,
        "full_score":     result.full_score,
        "needs_review":   result.confidence < 0.7,
        "confidence":     result.confidence,
        "ai_feedback":    result.overall_comment,
        "rule_results":   [r.model_dump() for r in result.rule_results],
    }


async def _run_llm_track(items: list[dict]) -> list[dict]:
    """LLM 推理核验轨，每 3 项一组并行处理。"""
    if not items:
        return []
    GROUP_SIZE = 3
    groups = [items[i:i + GROUP_SIZE] for i in range(0, len(items), GROUP_SIZE)]
    all_results = []
    for group in groups:
        group_results = await asyncio.gather(
            *[_review_one_llm(item) for item in group],
            return_exceptions=True,
        )
        for item, result in zip(group, group_results):
            if isinstance(result, Exception):
                logger.warning(
                    "verification_llm.item_failed",
                    item_id=item["item_id"],
                    error=str(result),
                )
                all_results.append({
                    "item_id":        item["item_id"],
                    "item_no":        item["item_no"],
                    "item_type":      "reasoning",
                    "risk_tag":       item.get("risk_tag", ""),
                    "content":        item.get("content", ""),
                    "extracted_value": item.get("extracted_value", ""),
                    "score":          0,
                    "full_score":     item["full_score"],
                    "needs_review":   True,
                    "confidence":     0.0,
                    "ai_feedback":    "AI 核验失败，已标记需人工复核",
                    "rule_results":   [],
                })
            else:
                all_results.append(result)
    return all_results


# ──────────────────────────────────────────────────────────────
# 第三轨：异常波动识别
# ──────────────────────────────────────────────────────────────

async def _review_one_anomaly(item: dict) -> dict:
    """对单个数据项执行异常波动识别。"""
    extracted_value = item.get("extracted_value") or "（未提取到数据）"
    prompt = ANOMALY_REVIEW_PROMPT.format(
        item_content=item["content"],
        extracted_value=extracted_value,
        full_score=item["full_score"],
    )
    llm = get_llm("verification_anomaly")
    response = await llm.ainvoke([
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=prompt),
    ])
    raw = _get_message_content(response).strip().replace("```json", "").replace("```", "").strip()
    try:
        data = json.loads(raw)
        feedback = data.get("feedback", [])
        score = min(int(data.get("score", 0)), item["full_score"])
        confidence = float(data.get("confidence", 0.5))
    except Exception:
        feedback = ["异常识别结果解析失败，请人工复核"]
        score = 0
        confidence = 0.0

    return {
        "item_id":        item["item_id"],
        "item_no":        item["item_no"],
        "item_type":      "anomaly",
        "risk_tag":       item.get("risk_tag", ""),
        "content":        item.get("content", ""),
        "extracted_value": extracted_value,
        "score":          score,
        "full_score":     item["full_score"],
        "confidence":     confidence,
        "needs_review":   confidence < 0.7 or score < item["full_score"] * 0.6,
        "quality_feedback": feedback,
        "ai_feedback":    "\n".join(feedback),
    }


async def _run_anomaly_track(items: list[dict]) -> list[dict]:
    """异常波动识别轨，顺序执行（一般检查项数量少）。"""
    results = []
    for item in items:
        results.append(await _review_one_anomaly(item))
    return results


# ──────────────────────────────────────────────────────────────
# 节点3：run_check_tracks — 三轨并行核验
# ──────────────────────────────────────────────────────────────

async def run_check_tracks_node(state: VerificationState) -> dict:
    """规则校验 + LLM 推理核验 + 异常波动识别三轨并行。"""
    items = state["parsed_items"]
    rows  = state.get("extracted_rows", [])

    rule_items    = [q for q in items if q["item_type"] == "rule_check"]
    llm_items     = [q for q in items if q["item_type"] == "reasoning"]
    anomaly_items = [q for q in items if q["item_type"] == "anomaly"]

    logger.info(
        "check_tracks.start",
        rule=len(rule_items),
        llm=len(llm_items),
        anomaly=len(anomaly_items),
    )

    raw = await asyncio.gather(
        _run_rule_track(rule_items, rows),
        _run_llm_track(llm_items),
        _run_anomaly_track(anomaly_items),
        return_exceptions=True,
    )

    rule_results    = raw[0] if not isinstance(raw[0], Exception) else []
    llm_results     = raw[1] if not isinstance(raw[1], Exception) else []
    anomaly_results = raw[2] if not isinstance(raw[2], Exception) else []

    for name, exc in zip(["rule", "llm", "anomaly"], raw):
        if isinstance(exc, Exception):
            logger.error(f"check_tracks.{name}_failed", error=str(exc))

    return {
        "rule_results":    rule_results,
        "llm_results":     llm_results,
        "anomaly_results": anomaly_results,
    }


# ──────────────────────────────────────────────────────────────
# 节点4：aggregate_results — 汇总预核验结果
# ──────────────────────────────────────────────────────────────

async def aggregate_results_node(state: VerificationState) -> dict:
    """合并三轨结果，按检查项序号排序，计算总分和需复核项数。"""
    all_results = (
        state.get("rule_results", [])
        + state.get("llm_results", [])
        + state.get("anomaly_results", [])
    )
    all_results.sort(key=lambda x: x.get("item_no", 0))

    total_score        = sum(r.get("score", 0) for r in all_results)
    full_score         = sum(r.get("full_score", 0) for r in all_results)
    score_rate         = round(total_score / full_score, 4) if full_score > 0 else 0.0
    needs_review_count = sum(1 for r in all_results if r.get("needs_review", False))

    summary = {
        "total_score":        total_score,
        "full_score":         full_score,
        "score_rate":         score_rate,
        "needs_review_count": needs_review_count,
        "by_item":            all_results,
    }

    logger.info(
        "aggregate_results.done",
        total_score=total_score, full_score=full_score,
        score_rate=score_rate, needs_review=needs_review_count,
    )
    return {"pre_review_summary": summary}


# ──────────────────────────────────────────────────────────────
# 节点5：analyze_risk_points — 风险点归纳
# ──────────────────────────────────────────────────────────────

async def analyze_risk_points_node(state: VerificationState) -> dict:
    """归纳未通过/存疑检查项的风险域，并给出复核建议。"""
    all_results = state.get("pre_review_summary", {}).get("by_item", [])
    failed_items = [r for r in all_results if r.get("score", 0) < r.get("full_score", 1)]

    if not failed_items:
        return {
            "risk_points":  [],
            "risk_summary": "本次财务数据全部通过核验，未发现异常。",
        }

    tagged = [r for r in failed_items if r.get("risk_tag")]
    untagged = [r for r in failed_items if not r.get("risk_tag")]
    tagged_risk: dict[str, dict] = {}
    for r in tagged:
        tag = r["risk_tag"]
        if tag not in tagged_risk:
            tagged_risk[tag] = {
                "tag": tag, "wrong_count": 0, "total_count": 0,
                "item_nos": [], "suggestion": "",
            }
        tagged_risk[tag]["wrong_count"] += 1
        tagged_risk[tag]["total_count"] += 1
        tagged_risk[tag]["item_nos"].append(r["item_no"])

    llm_risk: list[dict] = []
    llm_summary = ""
    if failed_items:
        wrong_desc = "\n".join([
            f"第{r['item_no']}项（{r['item_type']}，{r['score']}/{r['full_score']}分）："
            f"\n  检查项：{r.get('content', r.get('ai_feedback', ''))[:200]}"
            f"\n  AI意见：{r.get('ai_feedback', '')[:150]}"
            for r in failed_items
        ])
        prompt = RISK_POINTS_ANALYSIS_PROMPT.format(wrong_questions=wrong_desc)
        structured_llm = get_structured_llm("verification_llm", RiskPointsReport)
        try:
            report: RiskPointsReport = await structured_llm.ainvoke([
                SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(content=prompt),
            ])
            llm_risk = [rp.model_dump() for rp in report.risk_points]
            llm_summary = report.overall_summary
        except Exception as e:
            logger.warning("analyze_risk_points.llm_failed", error=str(e))
            llm_summary = "风险点归纳失败，请复核人根据检查项人工判断。"

    merged_tags = set(tagged_risk.keys())
    final_risk = []
    for rp in llm_risk:
        tag = rp.get("tag", "")
        if tag in tagged_risk:
            tagged_risk[tag]["suggestion"] = rp.get("suggestion", "")
        elif tag not in merged_tags:
            final_risk.append(rp)
            merged_tags.add(tag)
    for rp in tagged_risk.values():
        if not rp["suggestion"]:
            rp["suggestion"] = f"建议重点复核 {rp['tag']} 相关数据。"
        final_risk.append(rp)

    final_risk.sort(key=lambda x: x.get("wrong_count", 0), reverse=True)
    return {
        "risk_points":  final_risk,
        "risk_summary": llm_summary or "已完成风险点归纳，请查看详情。",
    }


# ──────────────────────────────────────────────────────────────
# 节点6：notify_reviewer — 通知复核人
# ──────────────────────────────────────────────────────────────

async def notify_reviewer_node(state: VerificationState) -> dict:
    """将核验任务推进到 pending_review，等待复核人确认。"""
    async with AsyncSessionLocal() as session:
        async with session.begin():
            await session.execute(
                text("""
                    UPDATE verification_jobs
                    SET status = 'pending_review', updated_at = NOW()
                    WHERE id = :job_id
                """),
                {"job_id": state["job_id"]},
            )
    logger.info("notify_reviewer.done", job_id=state["job_id"])
    return {"reviewer_notified": True}


# ──────────────────────────────────────────────────────────────
# 节点7：reviewer_review — Human-in-the-Loop 暂停点
# ──────────────────────────────────────────────────────────────

async def reviewer_review_node(state: VerificationState) -> dict:
    """Human-in-the-Loop 核心节点：冻结图执行，等待复核人确认。"""
    display_data = {
        "job_id":              state["job_id"],
        "student_id":          state["student_id"],
        "pre_review_summary":  state.get("pre_review_summary", {}),
        "risk_points":         state.get("risk_points", []),
        "risk_summary":        state.get("risk_summary", ""),
        "message":             "请检查 AI 预核验结果和风险点归纳，确认无误后点击发布。",
    }
    reviewer_decision = interrupt(display_data)
    logger.info(
        "reviewer_review.resumed",
        job_id=state["job_id"],
        action=reviewer_decision.get("action", "unknown"),
    )
    return {"reviewer_decision": reviewer_decision}


# ──────────────────────────────────────────────────────────────
# 节点8：apply_reviewer_decision — 合并复核人修改
# ──────────────────────────────────────────────────────────────

async def apply_reviewer_decision_node(state: VerificationState) -> dict:
    """将复核人决策合并到核验结果中。"""
    decision      = state.get("reviewer_decision", {})
    action        = decision.get("action", "approve")
    modifications = decision.get("modifications", [])
    all_results = list(state.get("pre_review_summary", {}).get("by_item", []))

    for r in all_results:
        r["final_score"] = r.get("score", 0)

    if action == "modify" and modifications:
        id_to_idx = {r["item_id"]: i for i, r in enumerate(all_results)}
        for mod in modifications:
            iid = mod.get("item_id")
            if iid in id_to_idx:
                idx = id_to_idx[iid]
                if "new_score" in mod:
                    all_results[idx]["reviewer_score"] = mod["new_score"]
                    all_results[idx]["final_score"]   = mod["new_score"]
                if "comment" in mod:
                    all_results[idx]["reviewer_comment"] = mod["comment"]
                all_results[idx]["reviewed_by"] = decision.get("reviewer_id", "")

    return {"final_results": all_results}


# ──────────────────────────────────────────────────────────────
# 节点9：publish_results — 发布核验结果
# ──────────────────────────────────────────────────────────────

async def publish_results_node(state: VerificationState) -> dict:
    """将最终核验结果写入数据库并发布。"""
    final_results = state.get("final_results", [])
    job_id        = state["job_id"]
    reviewer_id   = state.get("reviewer_decision", {}).get("reviewer_id", "") or None
    risk_points   = state.get("risk_points", [])

    async with AsyncSessionLocal() as session:
        async with session.begin():
            for r in final_results:
                await session.execute(
                    text("DELETE FROM verification_results WHERE job_id = :job_id AND item_id = :item_id"),
                    {"job_id": job_id, "item_id": r["item_id"]},
                )
                await session.execute(
                    text("""
                        INSERT INTO verification_results (
                            id, job_id, item_id, item_type,
                            risk_tag, extracted_value,
                            ai_score, ai_feedback, ai_raw_result,
                            reviewer_score, reviewer_comment, final_score,
                            needs_review, reviewed_by, reviewed_at
                        ) VALUES (
                            :id, :job_id, :item_id, :item_type,
                            :risk_tag, :extracted_value,
                            :ai_score, :ai_feedback, :ai_raw_result,
                            :reviewer_score, :reviewer_comment, :final_score,
                            :needs_review, :reviewed_by, NOW()
                        )
                    """),
                    {
                        "id":              str(uuid.uuid4()),
                        "job_id":          job_id,
                        "item_id":         r["item_id"],
                        "item_type":       r["item_type"],
                        "risk_tag":        r.get("risk_tag", ""),
                        "extracted_value": r.get("extracted_value", ""),
                        "ai_score":        r.get("score", 0),
                        "ai_feedback":     r.get("ai_feedback", ""),
                        "ai_raw_result":   json.dumps(r, ensure_ascii=False),
                        "reviewer_score":  r.get("reviewer_score"),
                        "reviewer_comment": r.get("reviewer_comment"),
                        "final_score":     r.get("final_score", r.get("score", 0)),
                        "needs_review":    r.get("needs_review", False),
                        "reviewed_by":     reviewer_id,
                    },
                )

            await session.execute(
                text("""
                    UPDATE verification_jobs
                    SET status              = 'published',
                        published_at        = NOW(),
                        updated_at          = NOW(),
                        risk_points         = :risk_points,
                        risk_summary        = :risk_summary
                    WHERE id = :job_id
                """),
                {
                    "job_id":       job_id,
                    "risk_points":  json.dumps(risk_points, ensure_ascii=False),
                    "risk_summary": state.get("risk_summary", ""),
                },
            )

    total_final = sum(r.get("final_score", 0) for r in final_results)
    full_score  = sum(r.get("full_score", 0) for r in final_results)
    return {
        "published": True,
        "structured_output": {
            "job_id":             job_id,
            "final_score":        total_final,
            "full_score":         full_score,
            "score_rate":         round(total_final / full_score, 4) if full_score else 0,
            "risk_points":        risk_points,
            "risk_summary":       state.get("risk_summary", ""),
            "published":          True,
        },
    }
