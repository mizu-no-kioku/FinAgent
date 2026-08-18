-- ============================================================
-- FinAgent 财智协审 PostgreSQL 数据库初始化脚本
-- Docker 启动时自动执行（挂载到 /docker-entrypoint-initdb.d/）
-- ============================================================

-- 启用 UUID 自动生成扩展
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ============================================================
-- 用户与权限表
-- ============================================================
CREATE TABLE IF NOT EXISTS users (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id       VARCHAR(64) NOT NULL DEFAULT 'tenant_default',
    username        VARCHAR(64) NOT NULL,
    email           VARCHAR(128) NOT NULL,
    password_hash   VARCHAR(256) NOT NULL,
    role            VARCHAR(16) NOT NULL CHECK (role IN ('student', 'teacher', 'admin')),
    class_id        UUID,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, email)
);
CREATE INDEX idx_users_tenant_id ON users (tenant_id);
CREATE INDEX idx_users_role ON users (role);
CREATE INDEX idx_users_class_id ON users (class_id);

-- ============================================================
-- 知识库待补充队列
-- ============================================================
CREATE TABLE IF NOT EXISTS knowledge_pending_queue (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id       VARCHAR(64) NOT NULL DEFAULT 'tenant_default',
    question        TEXT NOT NULL,
    student_id      UUID REFERENCES users(id),
    confidence      FLOAT NOT NULL,
    status          VARCHAR(16) NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'resolved', 'dismissed')),
    resolved_by     UUID REFERENCES users(id),
    resolved_at     TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_knowledge_pending_queue_tenant_id ON knowledge_pending_queue (tenant_id);
CREATE INDEX idx_knowledge_pending_queue_status ON knowledge_pending_queue (status);

-- ============================================================
-- 财务数据核验相关表
-- ============================================================
CREATE TABLE IF NOT EXISTS verification_projects (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id       VARCHAR(64) NOT NULL DEFAULT 'tenant_default',
    title           VARCHAR(256) NOT NULL,
    description     TEXT,
    category        VARCHAR(64) DEFAULT 'financial_statement',
    created_by      UUID REFERENCES users(id),
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_verification_projects_tenant_id ON verification_projects (tenant_id);

CREATE TABLE IF NOT EXISTS verification_items (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id       VARCHAR(64) NOT NULL DEFAULT 'tenant_default',
    project_id      UUID REFERENCES verification_projects(id) ON DELETE CASCADE,
    item_no         INT NOT NULL,
    item_type       VARCHAR(16) NOT NULL
                    CHECK (item_type IN ('rule_check', 'reasoning', 'anomaly')),
    content         TEXT NOT NULL,
    expected_value  TEXT,
    score           INT NOT NULL DEFAULT 10,
    risk_tag        VARCHAR(128),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_verification_items_project_id ON verification_items (project_id);
CREATE INDEX idx_verification_items_risk_tag ON verification_items (risk_tag);

CREATE TABLE IF NOT EXISTS verification_point_rules (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    item_id         UUID REFERENCES verification_items(id) ON DELETE CASCADE,
    rule_desc       TEXT NOT NULL,
    rule_score      INT NOT NULL,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    confirmed_by    UUID REFERENCES users(id),
    confirmed_at    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_verification_point_rules_item_id ON verification_point_rules (item_id);

CREATE TABLE IF NOT EXISTS verification_jobs (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id       VARCHAR(64) NOT NULL DEFAULT 'tenant_default',
    project_id      UUID REFERENCES verification_projects(id),
    student_id      UUID REFERENCES users(id),
    source          VARCHAR(16) NOT NULL DEFAULT 'excel'
                    CHECK (source IN ('excel', 'csv', 'pdf')),
    file_minio_path VARCHAR(512),
    status          VARCHAR(16) NOT NULL DEFAULT 'submitted'
                    CHECK (status IN ('submitted', 'ai_processing', 'pending_review', 'reviewed', 'published')),
    submitted_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    published_at    TIMESTAMPTZ,
    risk_points          JSONB,
    risk_summary         TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (project_id, student_id)
);
CREATE INDEX idx_verification_jobs_tenant_id ON verification_jobs (tenant_id);
CREATE INDEX idx_verification_jobs_project_id ON verification_jobs (project_id);
CREATE INDEX idx_verification_jobs_student_id ON verification_jobs (student_id);
CREATE INDEX idx_verification_jobs_status ON verification_jobs (status);

CREATE TABLE IF NOT EXISTS verification_results (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    job_id          UUID REFERENCES verification_jobs(id) ON DELETE CASCADE,
    item_id         UUID REFERENCES verification_items(id),
    item_type       VARCHAR(16) NOT NULL,
    risk_tag        VARCHAR(128),
    extracted_value TEXT,
    ai_score        INT,
    ai_feedback     TEXT,
    ai_raw_result   JSONB,
    reviewer_score  INT,
    reviewer_comment TEXT,
    final_score     INT,
    needs_review    BOOLEAN NOT NULL DEFAULT FALSE,
    reviewed_by     UUID REFERENCES users(id),
    reviewed_at     TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_verification_results_job_id ON verification_results (job_id);
CREATE INDEX idx_verification_results_needs_review ON verification_results (needs_review);
CREATE INDEX idx_verification_results_risk_tag ON verification_results (risk_tag);

-- ============================================================
-- 合规风险审查相关表
-- ============================================================
CREATE TABLE IF NOT EXISTS compliance_reviews (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id       VARCHAR(64) NOT NULL DEFAULT 'tenant_default',
    student_id      UUID REFERENCES users(id),
    doc_minio_path  VARCHAR(512) NOT NULL,
    structured_data JSONB,
    scores          JSONB,
    issues          JSONB,
    summary         JSONB,
    status          VARCHAR(16) NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'processing', 'done', 'failed')),
    error_msg       TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_compliance_reviews_tenant_id ON compliance_reviews (tenant_id);
CREATE INDEX idx_compliance_reviews_student_id ON compliance_reviews (student_id);
CREATE INDEX idx_compliance_reviews_status ON compliance_reviews (status);

-- ============================================================
-- 智能尽调相关表
-- ============================================================
CREATE TABLE IF NOT EXISTS diligence_questions (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id       VARCHAR(64) NOT NULL DEFAULT 'tenant_default',
    content         TEXT NOT NULL,
    difficulty      VARCHAR(8) NOT NULL DEFAULT 'medium'
                    CHECK (difficulty IN ('easy', 'medium', 'hard')),
    tags            JSONB NOT NULL DEFAULT '[]',
    target_scope    VARCHAR(128) NOT NULL DEFAULT 'general',
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_by      UUID REFERENCES users(id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_diligence_questions_tenant_id     ON diligence_questions (tenant_id);
CREATE INDEX idx_diligence_questions_target_scope  ON diligence_questions (target_scope);
CREATE INDEX idx_diligence_questions_difficulty    ON diligence_questions (difficulty);
CREATE INDEX idx_diligence_questions_is_active     ON diligence_questions (is_active);

CREATE TABLE IF NOT EXISTS diligence_sessions (
    id                   UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id            VARCHAR(64) NOT NULL DEFAULT 'tenant_default',
    student_id           UUID REFERENCES users(id),
    session_id           VARCHAR(128) NOT NULL,
    thread_id            VARCHAR(128) NOT NULL UNIQUE,
    target_scope         VARCHAR(128) NOT NULL DEFAULT '',
    compliance_review_id UUID REFERENCES compliance_reviews(id),
    summary              TEXT,
    report               JSONB,
    overall_score        INT,
    status               VARCHAR(16) NOT NULL DEFAULT 'in_progress'
                         CHECK (status IN ('in_progress', 'finished')),
    finished_at          TIMESTAMPTZ,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_diligence_sessions_tenant_id  ON diligence_sessions (tenant_id);
CREATE INDEX idx_diligence_sessions_student_id ON diligence_sessions (student_id);
CREATE INDEX idx_diligence_sessions_session_id ON diligence_sessions (session_id);
CREATE INDEX idx_diligence_sessions_status     ON diligence_sessions (status);

-- ============================================================
-- 财务制度问答会话表
-- ============================================================
CREATE TABLE IF NOT EXISTS fin_qa_sessions (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id       VARCHAR(64) NOT NULL DEFAULT 'tenant_default',
    student_id      UUID REFERENCES users(id),
    thread_id       VARCHAR(128) NOT NULL UNIQUE,
    summary         TEXT,
    summary_version INT NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_fin_qa_sessions_tenant_id ON fin_qa_sessions (tenant_id);
CREATE INDEX idx_fin_qa_sessions_student_id ON fin_qa_sessions (student_id);
CREATE INDEX idx_fin_qa_sessions_thread_id ON fin_qa_sessions (thread_id);

-- ============================================================
-- 自动更新 updated_at 触发器
-- ============================================================
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'users',
        'verification_projects', 'verification_jobs', 'verification_results',
        'compliance_reviews', 'diligence_sessions',
        'diligence_questions', 'fin_qa_sessions'
    ]
    LOOP
        EXECUTE format('
            CREATE TRIGGER trg_%s_updated_at
            BEFORE UPDATE ON %s
            FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
        ', t, t);
    END LOOP;
END;
$$;
