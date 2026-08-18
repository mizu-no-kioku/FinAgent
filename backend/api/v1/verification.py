import asyncio
import os
import tempfile
import uuid

from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException, status
from pydantic import BaseModel
from langgraph.types import Command
from sqlalchemy import text

from backend.agents.verification.graph import build_verification_graph
from backend.dependencies import get_current_user, AsyncSessionLocal
from backend.core.memory import build_config
from backend.core.logger import get_logger

router = APIRouter()
logger = get_logger(__name__)

_graph = build_verification_graph()
_background_tasks: set[asyncio.Task] = set()


@router.post("/submit", status_code=202)
async def submit_verification(
    project_id: str = Form(...),
    file:    UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    """
    财务人员提交财务数据文件（Excel/CSV/PDF），触发 AI 三轨核验（异步后台）。
    立即返回 202 和 job_id，核验在后台异步完成。
    """
    filename = (file.filename or "").lower()
    if not filename.endswith((".xlsx", ".xls", ".csv", ".pdf")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="仅支持 .xlsx / .xls / .csv / .pdf 格式",
        )

    job_id = str(uuid.uuid4())
    student_id = current_user["user_id"]
    ext = os.path.splitext(filename)[1]
    tmp_path = os.path.join(tempfile.gettempdir(), f"{job_id}{ext}")

    content = await file.read()
    with open(tmp_path, "wb") as f:
        f.write(content)

    async with AsyncSessionLocal() as session:
        project_row = (await session.execute(
            text("SELECT id FROM verification_projects WHERE id = :project_id AND tenant_id = :tenant_id"),
            {"project_id": project_id, "tenant_id": current_user["tenant_id"]},
        )).fetchone()

    if not project_row:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"核验项目 ID 不存在（{project_id}）。"
                "本地开发环境请先运行 python scripts/seed_standard_verification.py。"
            ),
        )

    existing_id: str | None = None
    async with AsyncSessionLocal() as session:
        row = (await session.execute(
            text("""
                SELECT id, status FROM verification_jobs
                WHERE project_id = :project_id AND student_id = :student_id
            """),
            {"project_id": project_id, "student_id": student_id},
        )).fetchone()

    if row:
        _existing_id, _existing_status = str(row[0]), row[1]
        if _existing_status in ("pending_review", "reviewed", "published"):
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="该核验项目已有待确认或已发布的结果，无法重新提交。",
            )
        existing_id = _existing_id

    async with AsyncSessionLocal() as session:
        async with session.begin():
            if existing_id:
                await session.execute(
                    text("DELETE FROM verification_jobs WHERE id = :id"),
                    {"id": existing_id},
                )
            await session.execute(
                text("""
                    INSERT INTO verification_jobs
                        (id, tenant_id, project_id, student_id, status, source, submitted_at)
                    VALUES
                        (:id, :tenant_id, :project_id, :student_id, 'ai_processing', :source, NOW())
                """),
                {
                    "id":         job_id,
                    "tenant_id":  current_user["tenant_id"],
                    "project_id": project_id,
                    "student_id": student_id,
                    "source":     ext.lstrip("."),
                },
            )

    config = build_config(current_user["user_id"], job_id)
    initial_state = {
        "messages":           [],
        "student_id":         current_user["user_id"],
        "tenant_id":          current_user["tenant_id"],
        "session_id":         job_id,
        "project_id":         project_id,
        "job_id":             job_id,
        "file_path":          tmp_path,
        "extracted_rows":     [],
        "extracted_text":     "",
        "parsed_items":       [],
        "rule_results":       [],
        "llm_results":        [],
        "anomaly_results":    [],
        "pre_review_summary": {},
        "risk_points":        [],
        "risk_summary":       "",
        "reviewer_decision":  None,
        "final_results":      [],
        "structured_output":  None,
        "fallback_used":      False,
        "reviewer_notified":  False,
        "published":          False,
    }

    def _on_task_done(t: asyncio.Task):
        _background_tasks.discard(t)
        task_failed = not t.cancelled() and t.exception() is not None
        if task_failed:
            logger.error(
                "verification.background_task_failed",
                job_id=job_id,
                error=str(t.exception()),
                exc_info=t.exception(),
            )

        async def _cleanup():
            if task_failed:
                try:
                    async with AsyncSessionLocal() as db_sess:
                        async with db_sess.begin():
                            await db_sess.execute(
                                text("""
                                    UPDATE verification_jobs
                                    SET status = 'submitted', updated_at = NOW()
                                    WHERE id = :job_id AND status = 'ai_processing'
                                """),
                                {"job_id": job_id},
                            )
                except Exception as db_err:
                    logger.warning(
                        "verification.status_reset_failed",
                        job_id=job_id,
                        error=str(db_err),
                    )
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

        cleanup_task = asyncio.ensure_future(_cleanup())
        _background_tasks.add(cleanup_task)
        cleanup_task.add_done_callback(_background_tasks.discard)

    task = asyncio.create_task(_graph.ainvoke(initial_state, config=config))
    _background_tasks.add(task)
    task.add_done_callback(_on_task_done)

    logger.info("verification.submitted", job_id=job_id, project_id=project_id)
    return {
        "job_id":  job_id,
        "status":  "ai_processing",
        "message": "财务数据已提交，AI 正在核验中，完成后等待复核人确认。",
    }


@router.get("/my-jobs")
async def list_my_jobs(current_user: dict = Depends(get_current_user)):
    """财务人员查询自己所有的核验任务记录"""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT vj.id AS job_id, vp.title AS project_title,
                       vj.project_id, vj.status, vj.submitted_at
                FROM verification_jobs vj
                LEFT JOIN verification_projects vp ON vp.id = vj.project_id
                WHERE vj.student_id = :student_id
                ORDER BY vj.submitted_at DESC
                LIMIT 20
            """),
            {"student_id": current_user["user_id"]},
        )
        rows = result.mappings().all()

    return {
        "items": [
            {
                "job_id":        str(r["job_id"]),
                "project_id":    str(r["project_id"]),
                "project_title": r["project_title"] or "",
                "status":        r["status"],
                "submitted_at":  r["submitted_at"].isoformat() if r["submitted_at"] else None,
            }
            for r in rows
        ]
    }


@router.get("/my-jobs/{job_id}")
async def get_my_job(
    job_id: str,
    current_user: dict = Depends(get_current_user),
):
    """财务人员查询核验状态与结果"""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT id, status, risk_points, risk_summary
                FROM verification_jobs
                WHERE id = :job_id AND student_id = :student_id
            """),
            {"job_id": job_id, "student_id": current_user["user_id"]},
        )
        row = result.mappings().fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="核验任务不存在")

    if row["status"] != "published":
        return {"job_id": job_id, "status": row["status"]}

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT vr.item_id, vr.item_type, vr.risk_tag,
                       vr.extracted_value, vr.ai_score, vr.ai_feedback,
                       vr.reviewer_score, vr.reviewer_comment, vr.final_score,
                       vr.needs_review, vr.ai_raw_result,
                       vi.item_no, vi.content, vi.expected_value, vi.score AS full_score
                FROM verification_results vr
                JOIN verification_items vi ON vi.id = vr.item_id
                WHERE vr.job_id = :job_id
                ORDER BY vi.item_no
            """),
            {"job_id": job_id},
        )
        reviews = result.mappings().all()

    by_item        = []
    total_score    = 0
    full_score_sum = 0
    for r in reviews:
        import json as _json
        raw = r["ai_raw_result"] or {}
        if isinstance(raw, str):
            try:
                raw = _json.loads(raw)
            except Exception:
                raw = {}
        final = r["final_score"] if r["final_score"] is not None else r["ai_score"]
        by_item.append({
            "item_id":         str(r["item_id"]),
            "item_no":         r["item_no"],
            "item_type":       r["item_type"],
            "full_score":      r["full_score"],
            "score":           r["ai_score"],
            "final_score":     final,
            "extracted_value": r["extracted_value"] or "",
            "expected_value":  r["expected_value"] or "",
            "ai_feedback":     r["ai_feedback"] or "",
            "reviewer_comment": r["reviewer_comment"] or "",
            "needs_review":    r["needs_review"],
            "rule_results":    raw.get("rule_results", []),
            "quality_feedback": raw.get("quality_feedback", []),
        })
        total_score    += final or 0
        full_score_sum += r["full_score"] or 0

    risk_points  = row["risk_points"] if isinstance(row["risk_points"], list) else []
    risk_summary = row["risk_summary"] or ""

    return {
        "job_id":       job_id,
        "status":       "published",
        "pre_review_summary": {
            "total_score": total_score,
            "full_score":  full_score_sum,
            "score_rate":  round(total_score / full_score_sum, 4) if full_score_sum else 0,
            "by_item":     by_item,
        },
        "risk_points":  risk_points,
        "risk_summary": risk_summary,
    }


@router.get("/pending-reviews")
async def get_pending_reviews(
    current_user: dict = Depends(get_current_user),
):
    """复核人获取所有待确认的核验任务（status=pending_review）"""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT
                    vj.id           AS job_id,
                    vj.student_id,
                    u.username      AS analyst_name,
                    vp.title        AS project_title,
                    vj.submitted_at
                FROM verification_jobs vj
                JOIN users u ON u.id = vj.student_id
                JOIN verification_projects vp ON vp.id = vj.project_id
                WHERE vj.tenant_id = :tenant_id
                  AND vj.status    = 'pending_review'
                ORDER BY vj.submitted_at DESC
            """),
            {"tenant_id": current_user["tenant_id"]},
        )
        rows = result.mappings().all()

    items = []
    for row in rows:
        job_id      = str(row["job_id"])
        pre_review  = {"total_score": 0, "full_score": 0, "needs_review_count": 0}
        risk_points = []
        try:
            thread_id = await _get_thread_id(job_id)
            config    = {"configurable": {"thread_id": thread_id}}
            snapshot  = await _graph.aget_state(config)
            if snapshot and snapshot.values:
                sv         = snapshot.values
                summary    = sv.get("pre_review_summary", {})
                pre_review = {
                    "total_score":        summary.get("total_score", 0),
                    "full_score":         summary.get("full_score", 0),
                    "needs_review_count": summary.get("needs_review_count", 0),
                }
                risk_points = sv.get("risk_points", [])
        except Exception as _e:
            logger.warning("verification.pending_review_state_read_failed",
                           job_id=job_id, error=str(_e))

        items.append({
            "job_id":        job_id,
            "analyst_name":  row["analyst_name"],
            "project_title": row["project_title"],
            "submitted_at":  row["submitted_at"].isoformat() if row["submitted_at"] else None,
            "pre_review":    pre_review,
            "risk_points":   risk_points[:3],
        })

    return {"items": items, "total": len(items)}


@router.get("/jobs/{job_id}/review")
async def get_job_review(
    job_id: str,
    current_user: dict = Depends(get_current_user),
):
    """复核人获取 AI 预核验详情（从 MemorySaver 读取图暂停时的 State）"""
    config = {"configurable": {"thread_id": await _get_thread_id(job_id)}}
    try:
        state_snapshot = await _graph.aget_state(config)
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"找不到该任务的核验状态：{e}")

    if not state_snapshot or not state_snapshot.values:
        raise HTTPException(status_code=404, detail="核验尚未完成或记录不存在")

    sv = state_snapshot.values
    return {
        "job_id":              job_id,
        "student_id":          sv.get("student_id", ""),
        "pre_review_summary":  sv.get("pre_review_summary", {}),
        "risk_points":         sv.get("risk_points", []),
        "risk_summary":        sv.get("risk_summary", ""),
    }


async def _get_thread_id(job_id: str) -> str:
    """从 verification_jobs 读 student_id，拼出 MemorySaver 的 thread_id"""
    from backend.core.memory import build_thread_id
    try:
        async with AsyncSessionLocal() as session:
            result = await session.execute(
                text("SELECT student_id FROM verification_jobs WHERE id = :job_id"),
                {"job_id": job_id},
            )
            row = result.fetchone()
            if row:
                return build_thread_id(str(row[0]), job_id)
    except Exception as e:
        logger.warning("verification.get_thread_id_failed", job_id=job_id, error=str(e))
    return f"student_unknown_session_{job_id}"


class ConfirmRequest(BaseModel):
    action:        str
    modifications: list[dict] = []


@router.post("/jobs/{job_id}/confirm")
async def confirm_review(
    job_id: str,
    req:    ConfirmRequest,
    current_user: dict = Depends(get_current_user),
):
    """复核人确认核验结果，恢复 interrupt，触发发布。"""
    if req.action not in ("approve", "modify"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="action 只能为 approve 或 modify",
        )

    thread_id = await _get_thread_id(job_id)
    config    = {"configurable": {"thread_id": thread_id}}
    decision  = {
        "action":        req.action,
        "modifications": req.modifications,
        "reviewer_id":   current_user["user_id"],
    }

    try:
        result = await _graph.ainvoke(Command(resume=decision), config=config)
    except Exception as e:
        logger.error("verification.confirm_failed", job_id=job_id, error=str(e))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"发布失败：{e}",
        )

    structured = result.get("structured_output", {}) or {}
    return {
        "job_id":        job_id,
        "status":        "published",
        "final_score":   structured.get("final_score", 0),
        "full_score":    structured.get("full_score", 0),
        "score_rate":    structured.get("score_rate", 0),
        "risk_points":   structured.get("risk_points", []),
        "risk_summary":  structured.get("risk_summary", ""),
    }
