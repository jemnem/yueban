-- ============================================================
-- 修复：云端 user_identities 为 squash 前旧对象（spec: email-otp-login 故障修复）
--
-- 现象（2026-12-05 云端实测）：baseline 台账记为已应用，但云端 user_identities
-- 缺 provider 列（PGRST204）、bind_identity 函数缺失（PGRST202）——旧表被
-- baseline 的 CREATE TABLE IF NOT EXISTS 跳过，未对齐到新 schema。
-- 后果：/api/auth/email/login 云端轨 bind_identity RPC 404 → 未处理异常 →
-- 裸 500（无 CORS 头）→ 浏览器 Failed to fetch。
-- 本迁移全部幂等，可重复执行。
-- ============================================================

-- 1. 对齐列结构（云端旧表缺 provider；bound_at/id 等以 IF NOT EXISTS 兜底）
ALTER TABLE user_identities
    ADD COLUMN IF NOT EXISTS provider VARCHAR(16) NOT NULL DEFAULT 'zhihu';
ALTER TABLE user_identities
    ADD COLUMN IF NOT EXISTS bound_at TIMESTAMPTZ NOT NULL DEFAULT now();

-- 2. 幂等补唯一约束（绑定幂等依赖 (anon_uuid, provider, zhihu_user_id)；
--    旧表若残留 (anon_uuid, zhihu_user_id) 唯一约束，provider 回填 'zhihu' 后语义兼容）
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_user_identities_pair') THEN
        ALTER TABLE user_identities
            ADD CONSTRAINT uq_user_identities_pair UNIQUE (anon_uuid, provider, zhihu_user_id);
    END IF;
END
$$;

-- 3. 补回 bind_identity（baseline 定义原样，幂等重建）
DROP FUNCTION IF EXISTS bind_identity(text, text, text, timestamptz);
CREATE OR REPLACE FUNCTION bind_identity(p_id text, p_anon_uuid text, p_provider text,
                                         p_zhihu_user_id text, p_bound_at timestamptz)
RETURNS void AS $$
    INSERT INTO user_identities (id, anon_uuid, provider, zhihu_user_id, bound_at)
    VALUES (p_id, p_anon_uuid, p_provider, p_zhihu_user_id, p_bound_at)
    ON CONFLICT (anon_uuid, provider, zhihu_user_id) DO NOTHING;
$$ LANGUAGE sql;
