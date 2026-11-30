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
    zhihu_user_id VARCHAR(64) NOT NULL,
    bound_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_user_identities_pair UNIQUE (anon_uuid, zhihu_user_id)
);
CREATE INDEX IF NOT EXISTS ix_user_identities_anon_uuid ON user_identities (anon_uuid);
CREATE INDEX IF NOT EXISTS ix_user_identities_zhihu_user_id ON user_identities (zhihu_user_id);

CREATE TABLE IF NOT EXISTS quota_counters (
    key   VARCHAR(64) PRIMARY KEY,
    count INTEGER   NOT NULL DEFAULT 0
);

ALTER TABLE admin_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_identities ENABLE ROW LEVEL SECURITY;
ALTER TABLE quota_counters ENABLE ROW LEVEL SECURITY;
