-- 全业务 schema（feature/cloudbase-pg P2，P3 建表部分提前）：剩余 9 张表一次建齐，
-- 使后续批次（B2 课题 CRUD/B3 游玩/B4 生成任务/B5 pipeline RPC）不被表依赖卡住。
-- 已建：app_settings（0001）/ admin_sessions + user_identities + quota_counters（0002）。
-- 列/约束/索引对齐 backend/app/models.py 的 SQLAlchemy 定义，供 P3 双轨校验。
-- RLS 统一姿势：开启且零策略 = 浏览器全拒；后端 service_role 绕过，权限由 API 层把守。

CREATE TABLE IF NOT EXISTS lessons (
    id              VARCHAR(32) PRIMARY KEY,  -- uid()
    topic           VARCHAR(200) NOT NULL,
    status          VARCHAR(20)  NOT NULL DEFAULT 'draft',  -- draft/generating/pending_review/approved/failed
    mode            VARCHAR(20)  NOT NULL DEFAULT 'textbook',  -- textbook/open
    description     TEXT         NULL,      -- 主题级描述（门户卡片/详情）
    dynasty         VARCHAR(16)  NOT NULL DEFAULT '',  -- 门户朝代归类枚举（app/dynasty.py），空=未人工归类
    content_json    JSONB        NULL,      -- 课前导读
    sandbox_json    JSONB        NULL,      -- 沙盘演练产物
    sandbox_status  VARCHAR(20)  NOT NULL DEFAULT '',
    inquiry_json    JSONB        NULL,      -- 深度探究产物
    inquiry_status  VARCHAR(20)  NOT NULL DEFAULT '',
    acquisition_json JSONB       NULL,      -- 素材采集报告
    facts_json      JSONB        NULL,      -- 7 维事实基座
    facts_rev       VARCHAR(24)  NOT NULL DEFAULT '',
    script_json     JSONB        NULL,      -- 剧本杀产物
    script_status   VARCHAR(20)  NOT NULL DEFAULT '',
    content_rev     VARCHAR(24)  NOT NULL DEFAULT '',  -- 产物绑定素材池版本
    sandbox_rev     VARCHAR(24)  NOT NULL DEFAULT '',
    script_rev      VARCHAR(24)  NOT NULL DEFAULT '',
    inquiry_rev     VARCHAR(24)  NOT NULL DEFAULT '',
    is_published    BOOLEAN      NOT NULL DEFAULT FALSE,
    published_at    TIMESTAMPTZ  NULL,
    script_version  INTEGER      NOT NULL DEFAULT 0,  -- 剧本画布乐观锁
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT ck_lessons_status CHECK (status IN ('draft','generating','pending_review','approved','failed')),
    CONSTRAINT ck_lessons_script_status CHECK (script_status IN ('','draft','generating','pending_review','approved','failed')),
    CONSTRAINT ck_lessons_sandbox_status CHECK (sandbox_status IN ('','draft','generating','pending_review','approved','failed')),
    CONSTRAINT ck_lessons_inquiry_status CHECK (inquiry_status IN ('','draft','generating','pending_review','approved','failed')),
    CONSTRAINT ck_lessons_mode CHECK (mode IN ('textbook','open'))
);

CREATE TABLE IF NOT EXISTS sources (
    id              SERIAL PRIMARY KEY,
    lesson_id       VARCHAR(32) NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
    external_id     VARCHAR(128) NOT NULL DEFAULT '',
    url             TEXT        NOT NULL,
    author          VARCHAR(128) NOT NULL DEFAULT '',
    title           VARCHAR(300) NOT NULL DEFAULT '',
    excerpt         TEXT        NOT NULL DEFAULT '',
    voteup          INTEGER     NOT NULL DEFAULT 0,
    authority_level INTEGER     NOT NULL DEFAULT 1,  -- 1-4
    content_hash    VARCHAR(64) NOT NULL DEFAULT '',
    excluded        BOOLEAN     NOT NULL DEFAULT FALSE,  -- 老师手剔，可恢复
    fetched_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_sources_authority CHECK (authority_level BETWEEN 1 AND 4)
);
CREATE INDEX IF NOT EXISTS ix_sources_lesson_id ON sources (lesson_id);

CREATE TABLE IF NOT EXISTS generation_tasks (
    id          SERIAL PRIMARY KEY,
    lesson_id   VARCHAR(32) NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
    stage       INTEGER     NOT NULL,  -- 0-10 主流程 / 101-104 沙盘 / 201-202 探究 / 299 采集哨兵 / 300+ 采集 / 400-404 剧本杀
    status      VARCHAR(20) NOT NULL DEFAULT 'pending',  -- pending/running/done/failed
    output_json JSONB       NULL,
    error       TEXT        NOT NULL DEFAULT '',
    retried     INTEGER     NOT NULL DEFAULT 0,
    started_at  TIMESTAMPTZ NULL,
    finished_at TIMESTAMPTZ NULL,
    CONSTRAINT uq_generation_tasks_lesson_stage UNIQUE (lesson_id, stage),
    CONSTRAINT ck_generation_tasks_status CHECK (status IN ('pending','running','done','failed')),
    CONSTRAINT ck_generation_tasks_stage CHECK (stage BETWEEN 0 AND 499)
);
CREATE INDEX IF NOT EXISTS ix_generation_tasks_lesson_id ON generation_tasks (lesson_id);

CREATE TABLE IF NOT EXISTS artifacts (
    id         SERIAL PRIMARY KEY,
    lesson_id  VARCHAR(32) NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
    kind       VARCHAR(32) NOT NULL,  -- svg
    path       TEXT        NOT NULL,
    size       INTEGER     NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_artifacts_lesson_id ON artifacts (lesson_id);

CREATE TABLE IF NOT EXISTS llm_usage (
    id                SERIAL PRIMARY KEY,
    lesson_id         VARCHAR(32) NOT NULL DEFAULT '',  -- 无 FK：用量记录允许先于行存在
    agent             VARCHAR(64) NOT NULL,
    prompt_tokens     INTEGER     NOT NULL DEFAULT 0,
    completion_tokens INTEGER     NOT NULL DEFAULT 0,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_llm_usage_lesson_id ON llm_usage (lesson_id);

CREATE TABLE IF NOT EXISTS inquiry_cards (
    id            VARCHAR(32) PRIMARY KEY,  -- uid()
    lesson_id     VARCHAR(32) NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
    student_name  VARCHAR(64) NOT NULL,
    stance        VARCHAR(120) NOT NULL,
    claim         TEXT        NOT NULL,
    evidence_json JSONB       NOT NULL,  -- [{source_idx, side, reason}]
    origin        VARCHAR(10) NOT NULL DEFAULT 'student',  -- student/ai
    status        VARCHAR(20) NOT NULL DEFAULT 'approved',  -- pending_review/approved/rejected
    feedback_note TEXT        NOT NULL DEFAULT '',
    decided_at    TIMESTAMPTZ NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_inquiry_cards_origin CHECK (origin IN ('student','ai')),
    CONSTRAINT ck_inquiry_cards_status CHECK (status IN ('pending_review','approved','rejected'))
);
CREATE INDEX IF NOT EXISTS ix_inquiry_cards_lesson_id ON inquiry_cards (lesson_id);

CREATE TABLE IF NOT EXISTS entitlements (
    id         VARCHAR(32) PRIMARY KEY,
    user_key   VARCHAR(64) NOT NULL,
    lesson_id  VARCHAR(32) NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
    source     VARCHAR(20) NOT NULL DEFAULT 'free',  -- free/payment/membership/redeem
    granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_entitlements_user_lesson UNIQUE (user_key, lesson_id),
    CONSTRAINT ck_entitlements_source CHECK (source IN ('free','payment','membership','redeem'))
);
CREATE INDEX IF NOT EXISTS ix_entitlements_user_key ON entitlements (user_key);
CREATE INDEX IF NOT EXISTS ix_entitlements_lesson_id ON entitlements (lesson_id);

CREATE TABLE IF NOT EXISTS content_drafts (
    id            SERIAL PRIMARY KEY,
    lesson_id     VARCHAR(32) NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
    product       VARCHAR(20) NOT NULL,  -- content/sandbox/script/inquiry
    draft_json    JSONB       NULL,
    status        VARCHAR(20) NOT NULL DEFAULT 'pending_review',  -- pending_review/approved/rejected
    feedback_note TEXT        NOT NULL DEFAULT '',  -- 驳回意见（下一版重生成的 feedback）
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at    TIMESTAMPTZ NULL,
    CONSTRAINT ck_content_drafts_product CHECK (product IN ('content','sandbox','script','inquiry')),
    CONSTRAINT ck_content_drafts_status CHECK (status IN ('pending_review','approved','rejected'))
);
CREATE INDEX IF NOT EXISTS ix_content_drafts_lesson_product ON content_drafts (lesson_id, product);
CREATE INDEX IF NOT EXISTS ix_content_drafts_lesson_id ON content_drafts (lesson_id);

CREATE TABLE IF NOT EXISTS play_sessions (
    id            VARCHAR(32) PRIMARY KEY,  -- uid()
    lesson_id     VARCHAR(32) NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
    session_type  VARCHAR(20) NOT NULL DEFAULT 'script',  -- script/sandbox/inquiry/guide
    channel       VARCHAR(20) NOT NULL DEFAULT 'admin',   -- admin/web/micro/aiworks
    user_id       VARCHAR(32) NOT NULL DEFAULT '',        -- admin 渠道="admin"；其他=匿名 uuid
    character_id  VARCHAR(32) NOT NULL DEFAULT '',        -- 所选角色 id（ops MVP-1），空=旧客户端/非角色局
    decision_seq  JSONB       NULL,  -- script/sandbox 决策序列（L2/L4 面板原料）
    abandon_node  VARCHAR(64) NOT NULL DEFAULT '',        -- 空 = 完局
    ending_id     VARCHAR(32) NOT NULL DEFAULT '',
    share_clicked BOOLEAN     NOT NULL DEFAULT FALSE,
    dwell_total_ms INTEGER    NOT NULL DEFAULT 0,
    verified      BOOLEAN     NOT NULL DEFAULT FALSE,  -- 完局可信标记（design D4 防伪造）
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_play_sessions_type CHECK (session_type IN ('script','sandbox','inquiry','guide')),
    CONSTRAINT ck_play_sessions_channel CHECK (channel IN ('admin','web','micro','aiworks'))
);
CREATE INDEX IF NOT EXISTS ix_play_sessions_lesson_id ON play_sessions (lesson_id);
CREATE INDEX IF NOT EXISTS ix_play_sessions_lesson_user ON play_sessions (lesson_id, user_id, session_type);
CREATE INDEX IF NOT EXISTS ix_play_sessions_lesson_char ON play_sessions (lesson_id, character_id, created_at);

-- ---------- 内容运营闭环 MVP-1（spec: add-content-ops-mvp1）----------
CREATE TABLE IF NOT EXISTS ops_rules (
    id            SERIAL PRIMARY KEY,
    rule_key      VARCHAR(64) NOT NULL,               -- 如 completion_rate_lag
    rule_version  INTEGER     NOT NULL DEFAULT 1,
    signal        VARCHAR(32) NOT NULL DEFAULT 'completion_rate',
    params        JSONB       NOT NULL DEFAULT '{}',  -- {lesson_gap_pp, sibling_gap_pp, ...}
    min_sample    INTEGER     NOT NULL DEFAULT 10,    -- 样本硬门槛
    insight_type  VARCHAR(20) NOT NULL DEFAULT 'action',
    enabled       BOOLEAN     NOT NULL DEFAULT TRUE,
    is_current    BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ux_ops_rules_key_version UNIQUE (rule_key, rule_version)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_ops_rules_current ON ops_rules (rule_key) WHERE is_current;

CREATE TABLE IF NOT EXISTS ops_runs (
    id               SERIAL PRIMARY KEY,
    trigger          VARCHAR(10) NOT NULL DEFAULT 'manual',  -- auto=惰性到期 / manual=手动
    window_start     TIMESTAMPTZ NOT NULL,
    window_end       TIMESTAMPTZ NOT NULL,
    window_days      INTEGER     NOT NULL DEFAULT 14,
    status           VARCHAR(10) NOT NULL DEFAULT 'running', -- running/done/failed
    started_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at      TIMESTAMPTZ NULL,
    insights_created INTEGER     NOT NULL DEFAULT 0,
    llm_calls        INTEGER     NOT NULL DEFAULT 0,
    summary          JSONB       NULL,
    CONSTRAINT ck_ops_runs_trigger CHECK (trigger IN ('auto','manual')),
    CONSTRAINT ck_ops_runs_status CHECK (status IN ('running','done','failed'))
);
CREATE INDEX IF NOT EXISTS ix_ops_runs_started_at ON ops_runs (started_at);

CREATE TABLE IF NOT EXISTS ops_insights (
    id              SERIAL PRIMARY KEY,
    rule_key        VARCHAR(64) NOT NULL,
    rule_version    INTEGER     NOT NULL DEFAULT 1,
    lesson_id       VARCHAR(32) NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
    character_id    VARCHAR(64) NOT NULL DEFAULT '',
    insight_type    VARCHAR(20) NOT NULL DEFAULT 'action',  -- action/observation
    window_start    TIMESTAMPTZ NOT NULL,
    window_end      TIMESTAMPTZ NOT NULL,
    window_days     INTEGER     NOT NULL DEFAULT 14,
    evidence        JSONB       NOT NULL DEFAULT '{}',
    llm_card        JSONB       NULL,  -- {title,diagnosis,revision_brief,expected_effect}
    llm_used        BOOLEAN     NOT NULL DEFAULT FALSE,
    status          VARCHAR(20) NOT NULL DEFAULT 'pending',
    rejected_reason TEXT        NOT NULL DEFAULT '',
    rejected_at     TIMESTAMPTZ NULL,  -- 14 天冷却基准
    run_id          INTEGER     NULL REFERENCES ops_runs(id) ON DELETE SET NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    archived_at     TIMESTAMPTZ NULL,
    CONSTRAINT ck_ops_insights_type CHECK (insight_type IN ('action','observation')),
    CONSTRAINT ck_ops_insights_status CHECK (status IN ('pending','adopted','rejected','archived'))
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_ops_insights_active
    ON ops_insights (rule_key, lesson_id, character_id) WHERE status IN ('pending','adopted');
CREATE INDEX IF NOT EXISTS ix_ops_insights_status ON ops_insights (status);
CREATE INDEX IF NOT EXISTS ix_ops_insights_lesson_id ON ops_insights (lesson_id);

CREATE TABLE IF NOT EXISTS ops_actions (
    id             SERIAL PRIMARY KEY,
    insight_id     INTEGER     NOT NULL UNIQUE REFERENCES ops_insights(id) ON DELETE CASCADE,
    lesson_id      VARCHAR(32) NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
    character_id   VARCHAR(64) NOT NULL DEFAULT '',
    product        VARCHAR(20) NOT NULL DEFAULT 'script',
    revision_brief TEXT        NOT NULL DEFAULT '',  -- 修订指令 = 管线 feedback
    status         VARCHAR(20) NOT NULL DEFAULT 'generating',
    review_round   INTEGER     NOT NULL DEFAULT 0,
    published_at   TIMESTAMPTZ NULL,
    verify_at      TIMESTAMPTZ NULL,  -- 上架 +14 天
    baseline_rate  FLOAT       NOT NULL DEFAULT 0,
    receipt        JSONB       NULL,
    error          TEXT        NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_ops_actions_product CHECK (product IN ('script')),
    CONSTRAINT ck_ops_actions_status
        CHECK (status IN ('generating','reviewing','published','done_valid','done_invalid','failed','abandoned'))
);

ALTER TABLE ops_rules ENABLE ROW LEVEL SECURITY;
ALTER TABLE ops_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE ops_insights ENABLE ROW LEVEL SECURITY;
ALTER TABLE ops_actions ENABLE ROW LEVEL SECURITY;

ALTER TABLE lessons ENABLE ROW LEVEL SECURITY;
ALTER TABLE sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE generation_tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE artifacts ENABLE ROW LEVEL SECURITY;
ALTER TABLE llm_usage ENABLE ROW LEVEL SECURITY;
ALTER TABLE inquiry_cards ENABLE ROW LEVEL SECURITY;
ALTER TABLE entitlements ENABLE ROW LEVEL SECURITY;
ALTER TABLE content_drafts ENABLE ROW LEVEL SECURITY;
ALTER TABLE play_sessions ENABLE ROW LEVEL SECURITY;
