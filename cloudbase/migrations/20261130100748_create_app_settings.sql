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
