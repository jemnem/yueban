-- ============================================================
-- 账号化进度（spec: add-account-profile-progress）
-- 1) admin_sessions.external_id：portal 会话签发时写入的外部ID，进度派生键 cb:<external_id> 由它推导
-- 2) user_profiles：账号资料（昵称），键=派生键，仅登录用户有行
-- 3) merge_anon_progress RPC：登录并入单语句原子化（网关无跨语句事务，design D3）——
--    play_sessions 匿名行改指派生键 + entitlements 匿名行复制到派生键（同课冲突跳过）
-- ============================================================

ALTER TABLE admin_sessions
    ADD COLUMN IF NOT EXISTS external_id VARCHAR(64) NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS user_profiles (
    user_key   VARCHAR(64) PRIMARY KEY,
    nickname   VARCHAR(64) NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

DROP FUNCTION IF EXISTS merge_anon_progress(text, text);
CREATE OR REPLACE FUNCTION merge_anon_progress(p_anon_uuid text, p_user_key text)
RETURNS void AS $$
    UPDATE play_sessions SET user_id = p_user_key WHERE user_id = p_anon_uuid;
    INSERT INTO entitlements (id, user_key, lesson_id, source, granted_at)
    SELECT md5(id || p_user_key), p_user_key, lesson_id, source, granted_at
    FROM entitlements WHERE user_key = p_anon_uuid
    ON CONFLICT (user_key, lesson_id) DO NOTHING;
$$ LANGUAGE sql;
