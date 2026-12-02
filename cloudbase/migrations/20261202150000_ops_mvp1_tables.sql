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
