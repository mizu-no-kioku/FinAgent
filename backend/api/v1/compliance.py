import asyncio
import os
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import text

from backend.agents.compliance.graph import build_compliance_graph
from backend.core.logger import get_logger
from backend.dependencies import AsyncSessionLocal, get_current_user

router = APIRouter()
logger = get_logger(__name__)

import threading
_graph_local = threading.local()

def _get_graph():
    if not hasattr(_graph_local, "graph"):
        _graph_local.graph = build_compliance_graph()
    return _graph_local.graph


_background_tasks: set[asyncio.Task] = set()
REVIEW_TIMEOUT_SECONDS = 15 * 60


async def _mark_review_failed(review_id: str, error_msg: str) -> None:
    async with AsyncSessionLocal() as session:
        await session.execute(
            text("""
                UPDATE compliance_reviews
                SET status = 'failed', error_msg = :error_msg, updated_at = NOW()
                WHERE id = :review_id AND status = 'processing'
            """),
            {"review_id": review_id, "error_msg": error_msg[:1000]},
        )
        await session.commit()


@router.post("/upload", status_code=202)
async def upload_document(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    """上传合同/发票 PDF 或 Word，触发异步合规审查，立即返回 review_id。"""
    filename = (file.filename or "").lower()
    if not filename.endswith((".pdf", ".docx")):
        raise HTTPException(status_code=400, detail="仅支持 PDF / Word(.docx) 格式")

    review_id  = str(uuid.uuid4())
    student_id = current_user["user_id"]
    tenant_id  = current_user["tenant_id"]

    MAX_FILE_SIZE = 20 * 1024 * 1024
    file_bytes = await file.read()
    if len(file_bytes) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="文件过大，最大支持 20MB")
    if not file_bytes:
        raise HTTPException(status_code=400, detail="上传文件为空")

    import tempfile
    ext = os.path.splitext(filename)[1]
    tmp_path = os.path.join(tempfile.gettempdir(), f"{review_id}_upload{ext}")
    with open(tmp_path, "wb") as f:
        f.write(file_bytes)
    logger.info("upload_document.file_saved", review_id=review_id, tmp_path=tmp_path)

    async with AsyncSessionLocal() as session:
        await session.execute(
            text("""
                INSERT INTO compliance_reviews (id, tenant_id, student_id, doc_minio_path, status)
                VALUES (:id, :tenant_id, :student_id, :doc_minio_path, 'processing')
            """),
            {"id": review_id, "tenant_id": tenant_id, "student_id": student_id,
             "doc_minio_path": f"documents/{student_id}/{review_id}{ext}"},
        )
        await session.commit()

    initial_state = {
        "messages": [], "student_id": student_id, "tenant_id": tenant_id,
        "review_id": review_id, "doc_minio_path": "", "doc_local_path": tmp_path,
        "raw_text": "", "page_count": 0, "structured": None,
        "dimension_scores": [], "weighted_score": 0.0, "issues": [],
        "summary": None, "fallback_used": False, "structured_output": None,
    }

    def _on_task_done(t: asyncio.Task):
        _background_tasks.discard(t)
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        mark_failed_msg = None
        if t.cancelled():
            mark_failed_msg = "审查任务被服务重启中断，请重试。"
        else:
            exc = t.exception()
            if exc:
                mark_failed_msg = f"审查任务执行失败：{exc}"
                logger.error("compliance.background_task_failed", review_id=review_id,
                             error=str(exc), exc_info=exc)
        if mark_failed_msg:
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(_mark_review_failed(review_id, mark_failed_msg))
            except RuntimeError:
                pass

    graph = _get_graph()
    task = asyncio.create_task(graph.ainvoke(initial_state))
    _background_tasks.add(task)
    task.add_done_callback(_on_task_done)
    logger.info("upload_document.task_started", review_id=review_id)

    return {
        "review_id": review_id, "status": "processing",
        "message": "财务文本已上传，正在合规审查中，预计 30-60 秒完成。",
    }


@router.get("/reviews/{review_id}")
async def get_review(review_id: str, current_user: dict = Depends(get_current_user)):
    """查询审查状态/结果。processing / done / failed / 404。"""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT id, status, scores, issues, summary, error_msg, created_at, updated_at
                FROM compliance_reviews
                WHERE id = :review_id AND student_id = :student_id
            """),
            {"review_id": review_id, "student_id": current_user["user_id"]},
        )
        row = result.mappings().fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="审查记录不存在")

    if row["status"] == "processing":
        last_ts = row["updated_at"] or row["created_at"]
        if isinstance(last_ts, datetime):
            elapsed = (datetime.now(timezone.utc) - last_ts).total_seconds()
            if elapsed >= REVIEW_TIMEOUT_SECONDS:
                timeout_msg = "审查任务超时或被中断，请重新上传后重试。"
                await _mark_review_failed(review_id, timeout_msg)
                return {"review_id": review_id, "status": "failed", "error_msg": timeout_msg}
        return {"review_id": review_id, "status": "processing"}

    if row["status"] == "failed":
        return {"review_id": review_id, "status": "failed",
                "error_msg": row.get("error_msg") or "审查任务失败，请重新上传。"}

    def _to_dict(v):
        if v is None:
            return {}
        if isinstance(v, (dict, list)):
            return v
        import json as _json
        return _json.loads(v)

    scores_data = _to_dict(row["scores"])
    return {
        "review_id": review_id, "status": "done",
        "weighted_score": scores_data.get("weighted_score", 0),
        "dimension_scores": scores_data.get("dimension_scores", []),
        "issues": _to_dict(row["issues"]) if not isinstance(row["issues"], list) else row["issues"],
        "summary": _to_dict(row["summary"]),
    }


@router.delete("/reviews/{review_id}", status_code=204)
async def delete_review(review_id: str, current_user: dict = Depends(get_current_user)):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                DELETE FROM compliance_reviews
                WHERE id = :review_id AND student_id = :student_id
            """),
            {"review_id": review_id, "student_id": current_user["user_id"]},
        )
        await session.commit()
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="记录不存在")


@router.get("/reviews")
async def list_reviews(current_user: dict = Depends(get_current_user)):
    """列出本人历史审查记录（摘要，按时间倒序）。"""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT id, status, created_at,
                       (scores::jsonb ->> 'weighted_score')::float AS weighted_score
                FROM compliance_reviews
                WHERE student_id = :student_id
                ORDER BY created_at DESC
                LIMIT 50
            """),
            {"student_id": current_user["user_id"]},
        )
        rows = result.mappings().all()

    items = [
        {"review_id": row["id"], "status": row["status"],
         "created_at": row["created_at"].isoformat() if row["created_at"] else None,
         "weighted_score": row["weighted_score"]}
        for row in rows
    ]
    return {"items": items, "total": len(items)}
