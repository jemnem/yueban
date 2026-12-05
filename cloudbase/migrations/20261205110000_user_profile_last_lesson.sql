-- ============================================================
-- 「上次玩的课件」（spec: portal-progress-stats D1）
-- user_profiles 加 last_lesson_id / last_played_at：门户数据接口成功返回时服务端自记，
-- 只记最近一次；「我的」页续读卡与服务端统计读此档案
-- ============================================================

ALTER TABLE user_profiles
    ADD COLUMN IF NOT EXISTS last_lesson_id VARCHAR(32) NOT NULL DEFAULT '';

ALTER TABLE user_profiles
    ADD COLUMN IF NOT EXISTS last_played_at TIMESTAMPTZ;
