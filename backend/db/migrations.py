# backend/db/migrations.py
#
# 启动时自动执行的 Schema 补丁（全部幂等，可重复运行）。
# 规则：
#   - 只写 ADD COLUMN IF NOT EXISTS / CREATE INDEX IF NOT EXISTS 等幂等 DDL
#   - 禁止写 DROP / TRUNCATE 等破坏性变更
#   - 每次 init_db.sql 新增字段，同步在 _MIGRATIONS 里追加一条

from sqlalchemy import text
from backend.dependencies import AsyncSessionLocal
from backend.core.logger import get_logger

logger = get_logger(__name__)

_MIGRATIONS: list[tuple[str, str]] = [
    (
        "verification_jobs.risk_points",
        "ALTER TABLE verification_jobs ADD COLUMN IF NOT EXISTS risk_points JSONB",
    ),
    (
        "verification_jobs.risk_summary",
        "ALTER TABLE verification_jobs ADD COLUMN IF NOT EXISTS risk_summary TEXT",
    ),
    (
        "idx_verification_jobs_student_created",
        "CREATE INDEX IF NOT EXISTS idx_verification_jobs_student_created "
        "ON verification_jobs (student_id, created_at DESC)",
    ),
    (
        "idx_compliance_reviews_student_created",
        "CREATE INDEX IF NOT EXISTS idx_compliance_reviews_student_created "
        "ON compliance_reviews (student_id, created_at DESC)",
    ),
    (
        "idx_diligence_sessions_student_created",
        "CREATE INDEX IF NOT EXISTS idx_diligence_sessions_student_created "
        "ON diligence_sessions (student_id, created_at DESC)",
    ),
]


async def run_migrations() -> None:
    """在应用启动时执行所有 Schema 补丁。单条失败只记录警告，不阻断启动。"""
    async with AsyncSessionLocal() as session:
        for desc, sql in _MIGRATIONS:
            try:
                await session.execute(text(sql))
                await session.commit()
                logger.debug("db.migration_applied", column=desc)
            except Exception as e:
                await session.rollback()
                err = str(e)
                if "already exists" not in err:
                    logger.warning("db.migration_failed", column=desc, error=err)

    logger.info("db.migrations_done", count=len(_MIGRATIONS))
