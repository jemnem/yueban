-- ============================================================
-- baseline_full_schema（squash 产物，2026-12-04）
-- 历史来源：20261130100748 ~ 20261202172000 共 14 个迁移按版本序拼接，
-- 内容与云端已应用 schema 等价（幂等语句，重复执行安全）。
-- 台账操作：14 条旧记录已 repair 为 reverted；本文件记为 applied（未在现库执行）。
-- 全新环境重放：tcb db pg migration up 只跑本文件即建齐全部表/函数/策略。
-- ============================================================

-- ============================================================
-- 来源迁移：20261130100748_create_app_settings.sql
-- ============================================================
-- 学伴配置中心表（CloudBase PG 试点，对应 backend/app/models.py 的 AppSetting）
-- 后端经 HTTP 网关（/v1/rdb/rest/app_settings）以 service_role API Key 访问
CREATE TABLE IF NOT EXISTS app_settings (
    key        VARCHAR(64) PRIMARY KEY,
    value      TEXT        NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 后端专用表：开启 RLS 且不建任何策略 = anon / authenticated 默认全拒；
-- 后端走 service_role API Key（绕过 RLS），浏览器无法直连读写此表
ALTER TABLE app_settings ENABLE ROW LEVEL SECURITY;

-- ============================================================
-- 来源迁移：20261130102109_create_session_quota_tables.sql
-- ============================================================
-- B1 域三张表（feature/cloudbase-pg P2）：会话 / 身份绑定 / 配额计数。
-- 列与默认值对齐 backend/app/models.py 的 SQLAlchemy 定义，供双轨校验（P3）。
-- RLS 统一姿势：开启且零策略 = anon/authenticated 浏览器全拒；
-- 后端走 service_role API Key（绕过 RLS），权限由 API 层把守。

CREATE TABLE IF NOT EXISTS admin_sessions (
    token      VARCHAR(64) PRIMARY KEY,  -- secrets.token_hex(32)
    kind       VARCHAR(10) NOT NULL DEFAULT 'admin',  -- admin/portal
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL DEFAULT now() + interval '7 days'
);

CREATE TABLE IF NOT EXISTS user_identities (
    id            VARCHAR(32) PRIMARY KEY,
    anon_uuid     VARCHAR(32) NOT NULL,
    provider      VARCHAR(16) NOT NULL DEFAULT 'zhihu',  -- zhihu / cloudbase_email
    zhihu_user_id VARCHAR(64) NOT NULL,  -- 外部用户 ID（列名保留，语义扩展）
    bound_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_user_identities_pair UNIQUE (anon_uuid, provider, zhihu_user_id)
);
CREATE INDEX IF NOT EXISTS ix_user_identities_anon_uuid ON user_identities (anon_uuid);
CREATE INDEX IF NOT EXISTS ix_user_identities_zhihu_user_id ON user_identities (zhihu_user_id);
CREATE INDEX IF NOT EXISTS ix_user_identities_external ON user_identities (provider, zhihu_user_id);

CREATE TABLE IF NOT EXISTS quota_counters (
    key   VARCHAR(64) PRIMARY KEY,
    count INTEGER   NOT NULL DEFAULT 0
);

ALTER TABLE admin_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_identities ENABLE ROW LEVEL SECURITY;
ALTER TABLE quota_counters ENABLE ROW LEVEL SECURITY;

-- ============================================================
-- 来源迁移：20261130102136_create_rpc_quota_helpers.sql
-- ============================================================
-- QuotaCounter / UserIdentity 原子操作下沉（P2-B1，feature/cloudbase-pg）
-- 背景：PostgREST 无跨语句事务，占坑防重放、计数自增、幂等绑定必须由
-- 数据库单语句保证原子性；后端经 /v1/rdb/rest/rpc/<fn> 调用。

-- nonce 一次性占坑（api/nonces.py verify_nonce_once）：
-- 插入成功 = RETURNING 有行 = found 为真；冲突忽略 = found 为假 → 重放拒绝
CREATE OR REPLACE FUNCTION claim_nonce(p_key text) RETURNS boolean AS $$
BEGIN
    INSERT INTO quota_counters (key, count)
    VALUES (p_key, 1)
    ON CONFLICT (key) DO NOTHING
    RETURNING true;
    RETURN found;
END;
$$ LANGUAGE plpgsql;
-- 计数原子自增并回读（api/play.py 每日玩量上限、tools/zhihu_client.py 配额）：
-- 无行则插入初值，有行则累加——单语句 upsert，无 check-then-set 竞态
CREATE OR REPLACE FUNCTION quota_increment(p_key text, p_n integer) RETURNS integer AS $$
    INSERT INTO quota_counters (key, count)
    VALUES (p_key, p_n)
    ON CONFLICT (key) DO UPDATE SET count = quota_counters.count + p_n
    RETURNING count;
$$ LANGUAGE sql;
-- 匿名 uuid ↔ 知乎 ID 幂等绑定（api/oauth.py callback）：
-- uq_user_identities_pair 唯一约束兜底并发双绑定，冲突跳过（绑定幂等）
DROP FUNCTION IF EXISTS bind_identity(text, text, text, timestamptz);
CREATE OR REPLACE FUNCTION bind_identity(p_id text, p_anon_uuid text, p_provider text,
                                         p_zhihu_user_id text, p_bound_at timestamptz)
RETURNS void AS $$
    INSERT INTO user_identities (id, anon_uuid, provider, zhihu_user_id, bound_at)
    VALUES (p_id, p_anon_uuid, p_provider, p_zhihu_user_id, p_bound_at)
    ON CONFLICT (anon_uuid, provider, zhihu_user_id) DO NOTHING;
$$ LANGUAGE sql;
-- ============================================================
-- 来源迁移：20261130102431_create_rpc_quota_helpers.sql
-- ============================================================
-- QuotaCounter / UserIdentity 原子操作下沉（P2-B1，feature/cloudbase-pg）
-- 背景：PostgREST 无跨语句事务，占坑防重放、计数自增、幂等绑定必须由
-- 数据库单语句保证原子性；后端经 /v1/rdb/rest/rpc/<fn> 调用。

-- nonce 一次性占坑（api/nonces.py verify_nonce_once）：
-- 插入成功 = found 为真；冲突忽略（DO NOTHING）= found 为假 → 重放拒绝。
-- 注意：PL/pgSQL 中 INSERT ... RETURNING 不带 INTO 会报 42601
-- （query has no destination for result data），判定一律用 found 变量。
CREATE OR REPLACE FUNCTION claim_nonce(p_key text) RETURNS boolean AS $$
BEGIN
    INSERT INTO quota_counters (key, count)
    VALUES (p_key, 1)
    ON CONFLICT (key) DO NOTHING;
    RETURN found;
END;
$$ LANGUAGE plpgsql;

-- 计数原子自增并回读（api/play.py 每日玩量上限、tools/zhihu_client.py 配额）：
-- 无行则插入初值，有行则累加——单语句 upsert，无 check-then-set 竞态
CREATE OR REPLACE FUNCTION quota_increment(p_key text, p_n integer) RETURNS integer AS $$
    INSERT INTO quota_counters (key, count)
    VALUES (p_key, p_n)
    ON CONFLICT (key) DO UPDATE SET count = quota_counters.count + p_n
    RETURNING count;
$$ LANGUAGE sql;

-- 匿名 uuid ↔ 知乎 ID 幂等绑定（api/oauth.py callback）：
-- uq_user_identities_pair 唯一约束兜底并发双绑定，冲突跳过（绑定幂等）
DROP FUNCTION IF EXISTS bind_identity(text, text, text, timestamptz);
CREATE OR REPLACE FUNCTION bind_identity(p_id text, p_anon_uuid text, p_provider text,
                                         p_zhihu_user_id text, p_bound_at timestamptz)
RETURNS void AS $$
    INSERT INTO user_identities (id, anon_uuid, provider, zhihu_user_id, bound_at)
    VALUES (p_id, p_anon_uuid, p_provider, p_zhihu_user_id, p_bound_at)
    ON CONFLICT (anon_uuid, provider, zhihu_user_id) DO NOTHING;
$$ LANGUAGE sql;

-- ============================================================
-- 来源迁移：20261130102651_create_full_schema.sql
-- ============================================================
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

-- ============================================================
-- 来源迁移：20261130102836_create_rpc_catalog_stats.sql
-- ============================================================
-- 目录页聚合查询下沉（P2-B2，feature/cloudbase-pg）：
-- PostgREST 无 group by 聚合原语，统计类查询一律建 RPC 函数。

-- 课件总数（api/lessons.py list_lessons 的 truncated 判定）
CREATE OR REPLACE FUNCTION lesson_count() RETURNS integer AS $$
    SELECT count(*)::integer FROM lessons;
$$ LANGUAGE sql;

-- 各课件的已审核 AI 观点数（api/catalog.py _inquiry_card_counts，一次聚合避免 N+1）；
-- 仅返回计数 >0 的行，缺失 = 0
CREATE OR REPLACE FUNCTION approved_ai_inquiry_counts(p_lesson_ids text[])
RETURNS TABLE (lesson_id text, cnt bigint) AS $$
    SELECT lesson_id, count(*) AS cnt
    FROM inquiry_cards
    WHERE lesson_id = ANY(p_lesson_ids) AND origin = 'ai' AND status = 'approved'
    GROUP BY lesson_id;
$$ LANGUAGE sql;

-- ============================================================
-- 来源迁移：20261130111735_create_rpc_review_gate.sql
-- ============================================================
-- 审核闸门原子操作下沉（P2-B4，feature/cloudbase-pg）：
-- approve 跨 content_drafts + lessons 两表（草稿 → 正式列 + rev 盖章 + 草稿留档），
-- reject 涉及草稿状态 + 正式列流转 + 预约草稿插入——PostgREST 无跨语句事务，
-- 均由数据库单事务保证；后端经 /v1/rdb/rest/rpc/<fn> 调用。
-- p_rev（素材版本）由后端 Python 侧计算（sources id 集 + facts_rev 的 SHA1 前缀），
-- 保持与 pipeline/materials.material_rev 同一算法，避免在 SQL 里复制哈希逻辑。
-- 错误码约定（后端映射 400）：no_pending_draft / still_generating / unknown_product。

CREATE OR REPLACE FUNCTION approve_product(p_lesson_id text, p_product text,
                                           p_rev text, p_now timestamptz)
RETURNS timestamptz AS $$
DECLARE
    d record;
BEGIN
    IF p_product NOT IN ('content','sandbox','script','inquiry') THEN
        RAISE EXCEPTION 'unknown_product';
    END IF;
    SELECT id, draft_json INTO d FROM content_drafts
        WHERE lesson_id = p_lesson_id AND product = p_product
          AND status = 'pending_review'
        ORDER BY id DESC LIMIT 1 FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'no_pending_draft'; END IF;
    IF d.draft_json IS NULL THEN RAISE EXCEPTION 'still_generating'; END IF;
    UPDATE content_drafts SET status = 'approved', decided_at = p_now WHERE id = d.id;
    IF p_product = 'content' THEN
        UPDATE lessons SET content_json = d.draft_json, status = 'approved',
               content_rev = p_rev, updated_at = p_now WHERE id = p_lesson_id;
    ELSIF p_product = 'sandbox' THEN
        UPDATE lessons SET sandbox_json = d.draft_json, sandbox_status = 'approved',
               sandbox_rev = p_rev, updated_at = p_now WHERE id = p_lesson_id;
    ELSIF p_product = 'script' THEN
        UPDATE lessons SET script_json = d.draft_json, script_status = 'approved',
               script_rev = p_rev, updated_at = p_now WHERE id = p_lesson_id;
    ELSE
        UPDATE lessons SET inquiry_json = d.draft_json, inquiry_status = 'approved',
               inquiry_rev = p_rev, updated_at = p_now WHERE id = p_lesson_id;
    END IF;
    RETURN p_now;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION reject_product(p_lesson_id text, p_product text,
                                          p_note text, p_now timestamptz)
RETURNS text AS $$
DECLARE
    d record;
    st text;
BEGIN
    IF p_product NOT IN ('content','sandbox','script','inquiry') THEN
        RAISE EXCEPTION 'unknown_product';
    END IF;
    SELECT id INTO d FROM content_drafts
        WHERE lesson_id = p_lesson_id AND product = p_product
          AND status = 'pending_review'
        ORDER BY id DESC LIMIT 1 FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'no_pending_draft'; END IF;
    UPDATE content_drafts SET status = 'rejected', feedback_note = p_note,
           decided_at = p_now WHERE id = d.id;
    SELECT CASE p_product WHEN 'content' THEN status
                          WHEN 'sandbox' THEN sandbox_status
                          WHEN 'script'  THEN script_status
                          ELSE inquiry_status END
      INTO st FROM lessons WHERE id = p_lesson_id;
    IF COALESCE(st, '') = 'approved' THEN
        -- 已通过产物驳回：旧版保持可见可玩，插入预约草稿表征「新版在途」
        INSERT INTO content_drafts (lesson_id, product, draft_json, status,
                                    feedback_note, created_at)
        VALUES (p_lesson_id, p_product, NULL, 'pending_review', p_note, p_now);
        UPDATE lessons SET updated_at = p_now WHERE id = p_lesson_id;
        RETURN 'reserved';
    END IF;
    -- 未过审产物驳回：置 generating，等待重新生成
    UPDATE lessons SET
        updated_at     = p_now,
        status         = CASE WHEN p_product = 'content'  THEN 'generating' ELSE status END,
        sandbox_status = CASE WHEN p_product = 'sandbox'  THEN 'generating' ELSE sandbox_status END,
        script_status  = CASE WHEN p_product = 'script'   THEN 'generating' ELSE script_status END,
        inquiry_status = CASE WHEN p_product = 'inquiry'  THEN 'generating' ELSE inquiry_status END
    WHERE id = p_lesson_id;
    RETURN 'generating';
END;
$$ LANGUAGE plpgsql;

-- ============================================================
-- 来源迁移：20261130121231_rpc_pipeline_store.sql
-- ============================================================
-- pipeline 数据原语 RPC（P2-B5b）：工序行原子 upsert + 失败联动产物状态。
-- 背景：REST 无跨语句事务；工序行 upsert 与「失败时 lesson 产物状态切换 +
-- 预约草稿收尾」必须由数据库单语句保证原子性。
-- 语义对齐 SQLA 路径（pipeline/runner._set/_fail、facts._stage、product_gate.fail_pending_reservation）：
--   status='running' → started_at=now(), finished_at=NULL（running 不保留旧结束时间）
--   其余 status        → finished_at=now()
--   output 为 NULL 时保留旧 output_json（重跑 running 不清产物）
--   error 截断 500 字符（与各 runner _set 的 error[:500] 口径一致）

CREATE OR REPLACE FUNCTION pipeline_stage_upsert(
  p_lesson_id text,
  p_stage int,
  p_status text,
  p_output jsonb DEFAULT NULL,
  p_error text DEFAULT '',
  p_retried int DEFAULT NULL
) RETURNS void AS $$
DECLARE
  v_id int;
BEGIN
  SELECT id INTO v_id FROM generation_tasks
   WHERE lesson_id = p_lesson_id AND stage = p_stage
   FOR UPDATE;
  IF v_id IS NULL THEN
    INSERT INTO generation_tasks
      (lesson_id, stage, status, output_json, error, retried, started_at, finished_at)
    VALUES
      (p_lesson_id, p_stage, p_status, p_output, left(p_error, 500),
       COALESCE(p_retried, 0),
       CASE WHEN p_status = 'running' THEN now() END,
       CASE WHEN p_status = 'running' THEN NULL ELSE now() END);
  ELSE
    UPDATE generation_tasks SET
      status = p_status,
      output_json = COALESCE(p_output, output_json),
      error = left(p_error, 500),
      retried = COALESCE(p_retried, retried),
      started_at = CASE WHEN p_status = 'running' THEN now() ELSE started_at END,
      finished_at = CASE WHEN p_status = 'running' THEN NULL ELSE now() END
    WHERE id = v_id;
  END IF;
END; $$ LANGUAGE plpgsql;


-- 阶段失败收尾（对齐 runner._fail / sandbox_runner._fail / script_runner._fail /
-- inquiry_runner._fail）：工序行标 failed + 产物状态联动。
-- p_product 为空或未知时只标工序（采集/事实抽取失败不动产物状态）。
--   产物 approved → 正式版保持可见，仅结束预约草稿（draft_json IS NULL 的
--     pending_review 行 → rejected，feedback_note 追加「生成失败: ...」）
--   其余状态      → 产物状态列置 failed
CREATE OR REPLACE FUNCTION pipeline_stage_fail(
  p_lesson_id text,
  p_stage int,
  p_product text,
  p_error text
) RETURNS void AS $$
DECLARE
  v_col text;
  v_status text;
  v_draft_id int;
  v_note text;
BEGIN
  PERFORM pipeline_stage_upsert(p_lesson_id, p_stage, 'failed', NULL, p_error);
  IF p_product IS NULL OR p_product = '' THEN
    RETURN;
  END IF;
  v_col := CASE p_product
    WHEN 'content' THEN 'status'
    WHEN 'sandbox' THEN 'sandbox_status'
    WHEN 'script'  THEN 'script_status'
    WHEN 'inquiry' THEN 'inquiry_status'
    ELSE NULL END;
  IF v_col IS NULL THEN
    RETURN;
  END IF;
  EXECUTE format('SELECT %I FROM lessons WHERE id = $1', v_col)
    INTO v_status USING p_lesson_id;
  IF v_status IS NULL THEN
    RETURN;  -- lesson 不存在：与 SQLA 路径「静默返回」一致
  END IF;
  IF v_status = 'approved' THEN
    SELECT id, feedback_note INTO v_draft_id, v_note FROM content_drafts
     WHERE lesson_id = p_lesson_id AND product = p_product
       AND status = 'pending_review' AND draft_json IS NULL
     ORDER BY id DESC LIMIT 1 FOR UPDATE;
    IF v_draft_id IS NOT NULL THEN
      v_note := CASE
        WHEN COALESCE(v_note, '') = '' THEN '生成失败: '
        ELSE v_note || ' | 生成失败: ' END || left(p_error, 200);
      UPDATE content_drafts
         SET status = 'rejected', feedback_note = v_note, decided_at = now()
       WHERE id = v_draft_id;
    END IF;
  ELSE
    EXECUTE format('UPDATE lessons SET %I = $1, updated_at = $2 WHERE id = $3', v_col)
      USING 'failed', now(), p_lesson_id;
  END IF;
END; $$ LANGUAGE plpgsql;

-- ============================================================
-- 来源迁移：20261130122016_rpc_acquire_claim.sql
-- ============================================================
-- 采集哨兵原子抢占（P2-B5b）：acquire 端点 stage=299 哨兵行。
-- 对齐 SQLA 路径（api/lessons.acquire）：先清超时残留哨兵（started_at < now()-cutoff），
-- 再 INSERT ... ON CONFLICT (lesson_id, stage) DO NOTHING——并发双触发只有一个成功。
-- RETURNS boolean：true=抢占成功；false=已被占用（409）。

CREATE OR REPLACE FUNCTION acquire_claim(
  p_lesson_id text,
  p_cutoff_minutes int DEFAULT 30
) RETURNS boolean AS $$
DECLARE
  v_id int;
BEGIN
  DELETE FROM generation_tasks
   WHERE lesson_id = p_lesson_id AND stage = 299
     AND started_at IS NOT NULL
     AND started_at < now() - (p_cutoff_minutes || ' minutes')::interval;
  INSERT INTO generation_tasks (lesson_id, stage, status, started_at)
  VALUES (p_lesson_id, 299, 'running', now())
  ON CONFLICT (lesson_id, stage) DO NOTHING
  RETURNING id INTO v_id;
  RETURN v_id IS NOT NULL;
END; $$ LANGUAGE plpgsql;

-- ============================================================
-- 来源迁移：20261130131026_reset_serial_sequences.sql
-- ============================================================
-- SERIAL 序列复位（数据搬迁收尾）：业务数据带显式 id 迁入后，序列仍停在 1，
-- 新增行会与已迁入的 id 冲突。按各表当前 max(id) 复位：
--   max > 0 → setval(seq, max, true)（下一值 = max+1）
--   空 表   → setval(seq, 1, false)（下一值 = 1）

SELECT setval(pg_get_serial_sequence('sources', 'id'),
              GREATEST(COALESCE((SELECT MAX(id) FROM sources), 1), 1),
              COALESCE((SELECT MAX(id) FROM sources), 0) > 0);
SELECT setval(pg_get_serial_sequence('generation_tasks', 'id'),
              GREATEST(COALESCE((SELECT MAX(id) FROM generation_tasks), 1), 1),
              COALESCE((SELECT MAX(id) FROM generation_tasks), 0) > 0);
SELECT setval(pg_get_serial_sequence('artifacts', 'id'),
              GREATEST(COALESCE((SELECT MAX(id) FROM artifacts), 1), 1),
              COALESCE((SELECT MAX(id) FROM artifacts), 0) > 0);
SELECT setval(pg_get_serial_sequence('llm_usage', 'id'),
              GREATEST(COALESCE((SELECT MAX(id) FROM llm_usage), 1), 1),
              COALESCE((SELECT MAX(id) FROM llm_usage), 0) > 0);
SELECT setval(pg_get_serial_sequence('content_drafts', 'id'),
              GREATEST(COALESCE((SELECT MAX(id) FROM content_drafts), 1), 1),
              COALESCE((SELECT MAX(id) FROM content_drafts), 0) > 0);

-- ============================================================
-- 来源迁移：20261201104500_created_at_indexes.sql
-- ============================================================
-- 20261201: 看板热路径索引（与 alembic f3d5b7c91e42 对应，双轨 schema 保持一致）
-- dashboard 按 created_at 过滤+排序（play_sessions）、课件列表按 created_at 倒序（lessons）
CREATE INDEX IF NOT EXISTS ix_play_sessions_created_at ON play_sessions (created_at);
CREATE INDEX IF NOT EXISTS ix_lessons_created_at ON lessons (created_at);

-- ============================================================
-- 来源迁移：20261201143000_lessons_dynasty_column.sql
-- ============================================================
ALTER TABLE public.lessons ADD COLUMN IF NOT EXISTS dynasty VARCHAR(16) NOT NULL DEFAULT '';
COMMENT ON COLUMN public.lessons.dynasty IS '门户朝代归类枚举（app/dynasty.py），空=未人工归类，非空时优先于关键词兜底';

-- ============================================================
-- 来源迁移：20261202150000_ops_mvp_tables.sql
-- ============================================================
-- 内容运营闭环 MVP-1（spec: add-content-ops-mvp1）：play_sessions.character_id + ops 四表 + R1 种子
-- 仅 schema 对齐（运营 API 走 SQLA 轨）；full_schema.sql 已含同结构 CREATE TABLE（新部署直建）

ALTER TABLE public.play_sessions ADD COLUMN IF NOT EXISTS character_id VARCHAR(32) NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS ix_play_sessions_lesson_char ON public.play_sessions (lesson_id, character_id, created_at);

CREATE TABLE IF NOT EXISTS public.ops_rules (
    id            SERIAL PRIMARY KEY,
    rule_key      VARCHAR(64) NOT NULL,
    rule_version  INTEGER     NOT NULL DEFAULT 1,
    signal        VARCHAR(32) NOT NULL DEFAULT 'completion_rate',
    params        JSONB       NOT NULL DEFAULT '{}',
    min_sample    INTEGER     NOT NULL DEFAULT 10,
    insight_type  VARCHAR(20) NOT NULL DEFAULT 'action',
    enabled       BOOLEAN     NOT NULL DEFAULT TRUE,
    is_current    BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ux_ops_rules_key_version UNIQUE (rule_key, rule_version)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_ops_rules_current ON public.ops_rules (rule_key) WHERE is_current;

CREATE TABLE IF NOT EXISTS public.ops_runs (
    id               SERIAL PRIMARY KEY,
    trigger          VARCHAR(10) NOT NULL DEFAULT 'manual',
    window_start     TIMESTAMPTZ NOT NULL,
    window_end       TIMESTAMPTZ NOT NULL,
    window_days      INTEGER     NOT NULL DEFAULT 14,
    status           VARCHAR(10) NOT NULL DEFAULT 'running',
    started_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at      TIMESTAMPTZ NULL,
    insights_created INTEGER     NOT NULL DEFAULT 0,
    llm_calls        INTEGER     NOT NULL DEFAULT 0,
    summary          JSONB       NULL,
    CONSTRAINT ck_ops_runs_trigger CHECK (trigger IN ('auto','manual')),
    CONSTRAINT ck_ops_runs_status CHECK (status IN ('running','done','failed'))
);
CREATE INDEX IF NOT EXISTS ix_ops_runs_started_at ON public.ops_runs (started_at);

CREATE TABLE IF NOT EXISTS public.ops_insights (
    id              SERIAL PRIMARY KEY,
    rule_key        VARCHAR(64) NOT NULL,
    rule_version    INTEGER     NOT NULL DEFAULT 1,
    lesson_id       VARCHAR(32) NOT NULL REFERENCES public.lessons(id) ON DELETE CASCADE,
    character_id    VARCHAR(64) NOT NULL DEFAULT '',
    insight_type    VARCHAR(20) NOT NULL DEFAULT 'action',
    window_start    TIMESTAMPTZ NOT NULL,
    window_end      TIMESTAMPTZ NOT NULL,
    window_days     INTEGER     NOT NULL DEFAULT 14,
    evidence        JSONB       NOT NULL DEFAULT '{}',
    llm_card        JSONB       NULL,
    llm_used        BOOLEAN     NOT NULL DEFAULT FALSE,
    status          VARCHAR(20) NOT NULL DEFAULT 'pending',
    rejected_reason TEXT        NOT NULL DEFAULT '',
    rejected_at     TIMESTAMPTZ NULL,
    run_id          INTEGER     NULL REFERENCES public.ops_runs(id) ON DELETE SET NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    archived_at     TIMESTAMPTZ NULL,
    CONSTRAINT ck_ops_insights_type CHECK (insight_type IN ('action','observation')),
    CONSTRAINT ck_ops_insights_status CHECK (status IN ('pending','adopted','rejected','archived'))
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_ops_insights_active
    ON public.ops_insights (rule_key, lesson_id, character_id) WHERE status IN ('pending','adopted');
CREATE INDEX IF NOT EXISTS ix_ops_insights_status ON public.ops_insights (status);
CREATE INDEX IF NOT EXISTS ix_ops_insights_lesson_id ON public.ops_insights (lesson_id);

CREATE TABLE IF NOT EXISTS public.ops_actions (
    id             SERIAL PRIMARY KEY,
    insight_id     INTEGER     NOT NULL UNIQUE REFERENCES public.ops_insights(id) ON DELETE CASCADE,
    lesson_id      VARCHAR(32) NOT NULL REFERENCES public.lessons(id) ON DELETE CASCADE,
    character_id   VARCHAR(64) NOT NULL DEFAULT '',
    product        VARCHAR(20) NOT NULL DEFAULT 'script',
    revision_brief TEXT        NOT NULL DEFAULT '',
    status         VARCHAR(20) NOT NULL DEFAULT 'generating',
    review_round   INTEGER     NOT NULL DEFAULT 0,
    published_at   TIMESTAMPTZ NULL,
    verify_at      TIMESTAMPTZ NULL,
    baseline_rate  FLOAT       NOT NULL DEFAULT 0,
    receipt        JSONB       NULL,
    error          TEXT        NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_ops_actions_product CHECK (product IN ('script')),
    CONSTRAINT ck_ops_actions_status
        CHECK (status IN ('generating','reviewing','published','done_valid','done_invalid','failed','abandoned'))
);

INSERT INTO public.ops_rules (rule_key, rule_version, signal, params, min_sample, insight_type, enabled, is_current)
SELECT 'completion_rate_lag', 1, 'completion_rate', '{"lesson_gap_pp": 10, "sibling_gap_pp": 15}'::jsonb,
       10, 'action', true, true
WHERE NOT EXISTS (SELECT 1 FROM public.ops_rules WHERE rule_key = 'completion_rate_lag');

ALTER TABLE public.ops_rules ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ops_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ops_insights ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ops_actions ENABLE ROW LEVEL SECURITY;

-- ============================================================
-- 来源迁移：20261202172000_ops_actions_rpc.sql
-- ============================================================
-- ops-mvp1 动作链 RPC（spec: add-ops-cloudbase-track）：
-- 网关无跨语句事务，「归档让位 + 插卡」「采纳 + 落任务」「放弃 + 回 pending」「打回累轮」
-- 均为多步写，下沉数据库函数保证原子性（先例：pipeline_stage_upsert / approve_product）。
-- 全部幂等（CREATE OR REPLACE），可重复执行；表结构沿用 20261202150000_ops_mvp_tables.sql。
--
-- 书写与排查注记：20261202160000 / 20261202171000 两版云端 stmt#0 报 syntax error near ">"，
-- 真因是 ops_emit_insight 里 GET DIAGNOSTICS v = ROW_COUNT > 0（RHS 只能是诊断项，不能是表达式），
-- 已改为先取 v_rowcount = ROW_COUNT 再比较；本地 docker PG 验证 4 函数 CREATE FUNCTION 通过。

-- 归档命中的活跃卡 + 插入新 pending 卡
-- 返回 {"id": 新卡 id, "archived": 是否归档了旧活跃卡}
-- 部分唯一索引 ux_ops_insights_active 保证每键一张活跃卡
CREATE OR REPLACE FUNCTION public.ops_emit_insight(
    p_rule_key TEXT, p_rule_version INT, p_lesson_id TEXT, p_character_id TEXT,
    p_insight_type TEXT, p_window_start TIMESTAMPTZ, p_window_end TIMESTAMPTZ,
    p_window_days INT, p_evidence JSONB, p_llm_card JSONB, p_llm_used BOOLEAN,
    p_run_id INT
) RETURNS JSONB AS $$
DECLARE
    v_archived BOOLEAN := FALSE;
    v_new_id INT;
    v_rowcount BIGINT;
BEGIN
    UPDATE public.ops_insights
       SET status = 'archived', archived_at = now(), updated_at = now()
     WHERE rule_key = p_rule_key AND lesson_id = p_lesson_id AND character_id = p_character_id
       AND status IN ('pending', 'adopted');
    GET DIAGNOSTICS v_rowcount = ROW_COUNT;
    v_archived := v_rowcount > 0;
    INSERT INTO public.ops_insights
        (rule_key, rule_version, lesson_id, character_id, insight_type,
         window_start, window_end, window_days, evidence, llm_card, llm_used, status, run_id)
    VALUES
        (p_rule_key, p_rule_version, p_lesson_id, p_character_id, p_insight_type,
         p_window_start, p_window_end, p_window_days, COALESCE(p_evidence, '{}'::jsonb),
         p_llm_card, COALESCE(p_llm_used, FALSE), 'pending', p_run_id)
    RETURNING id INTO v_new_id;
    RETURN jsonb_build_object('id', v_new_id, 'archived', v_archived);
END; $$ LANGUAGE plpgsql;

-- 采纳：校验 + 插 generating 任务 + 洞察置 adopted（单事务）
-- 业务错误 RAISE 由存储层映射 409；返回新任务 id
CREATE OR REPLACE FUNCTION public.ops_adopt_insight(
    p_insight_id INT, p_revision_brief TEXT, p_baseline_rate DOUBLE PRECISION, p_now TIMESTAMPTZ
) RETURNS INT AS $$
DECLARE
    v_insight public.ops_insights%ROWTYPE;
    v_action_id INT;
BEGIN
    SELECT * INTO v_insight FROM public.ops_insights WHERE id = p_insight_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION '洞察不存在';
    END IF;
    IF v_insight.status = 'adopted' THEN
        RAISE EXCEPTION '该洞察已被采纳，勿重复操作';
    END IF;
    IF v_insight.status <> 'pending' THEN
        RAISE EXCEPTION '洞察当前状态 %，不可采纳', v_insight.status;
    END IF;
    IF v_insight.insight_type <> 'action' THEN
        RAISE EXCEPTION '观察卡不含修订指令，不可采纳';
    END IF;
    IF COALESCE(p_revision_brief, '') = '' THEN
        RAISE EXCEPTION '该卡无 AI 修订指令（纯数据卡），不可采纳';
    END IF;
    UPDATE public.ops_insights SET status = 'adopted', updated_at = p_now WHERE id = p_insight_id;
    INSERT INTO public.ops_actions
        (insight_id, lesson_id, character_id, product, revision_brief, status,
         baseline_rate, created_at, updated_at)
    VALUES
        (p_insight_id, v_insight.lesson_id, v_insight.character_id, 'script',
         p_revision_brief, 'generating', p_baseline_rate, p_now, p_now)
    RETURNING id INTO v_action_id;
    RETURN v_action_id;
END; $$ LANGUAGE plpgsql;

-- 放弃：任务置 abandoned；洞察在 adopted/archived 且无其他活跃卡占位时回 pending（防孤儿卡）
CREATE OR REPLACE FUNCTION public.ops_abandon_action(p_action_id INT, p_now TIMESTAMPTZ)
RETURNS TEXT AS $$
DECLARE
    v_action public.ops_actions%ROWTYPE;
    v_insight public.ops_insights%ROWTYPE;
    v_occupied BOOLEAN;
BEGIN
    SELECT * INTO v_action FROM public.ops_actions WHERE id = p_action_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION '任务不存在';
    END IF;
    IF v_action.status NOT IN ('generating', 'failed') THEN
        RAISE EXCEPTION '任务当前状态 %，不可放弃', v_action.status;
    END IF;
    UPDATE public.ops_actions SET status = 'abandoned', updated_at = p_now WHERE id = p_action_id;
    SELECT * INTO v_insight FROM public.ops_insights WHERE id = v_action.insight_id;
    IF FOUND AND v_insight.status IN ('adopted', 'archived') THEN
        SELECT EXISTS (
            SELECT 1 FROM public.ops_insights o
             WHERE o.rule_key = v_insight.rule_key AND o.lesson_id = v_insight.lesson_id
               AND o.character_id = v_insight.character_id
               AND o.status IN ('pending', 'adopted') AND o.id <> v_insight.id
        ) INTO v_occupied;
        IF NOT v_occupied THEN
            UPDATE public.ops_insights SET status = 'pending', updated_at = p_now
             WHERE id = v_insight.id;
        END IF;
    END IF;
    RETURN 'abandoned';
END; $$ LANGUAGE plpgsql;

-- 打回钩子：最新 reviewing 任务 review_round+1（>2 → failed）
-- 无对应任务静默返回空串；返回 'reviewing' | 'failed' | ''
CREATE OR REPLACE FUNCTION public.ops_bump_review_round(p_lesson_id TEXT, p_now TIMESTAMPTZ)
RETURNS TEXT AS $$
DECLARE
    v_action_id INT;
    v_round INT;
BEGIN
    SELECT id INTO v_action_id FROM public.ops_actions
     WHERE lesson_id = p_lesson_id AND product = 'script' AND status = 'reviewing'
     ORDER BY created_at DESC LIMIT 1;
    IF NOT FOUND THEN
        RETURN '';
    END IF;
    UPDATE public.ops_actions
       SET review_round = review_round + 1, updated_at = p_now
     WHERE id = v_action_id
    RETURNING review_round INTO v_round;
    IF v_round > 2 THEN
        UPDATE public.ops_actions
           SET status = 'failed',
               error = '审核打回 ' || v_round || ' 轮，超出上限，请人工处理'
         WHERE id = v_action_id;
        RETURN 'failed';
    END IF;
    RETURN 'reviewing';
END; $$ LANGUAGE plpgsql;

