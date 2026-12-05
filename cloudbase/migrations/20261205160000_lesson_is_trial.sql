-- ============================================================
-- 匿名权益分层：体验卷标记（spec: add-anon-trial-entitlement D1）
-- lessons 加 is_trial：admin 课件列表可勾选；「本期体验」= 当前全部
-- is_trial=true 的已上架课件；匿名用户仅体验卷可达（play 入口 403 拦截）
-- ============================================================

ALTER TABLE lessons
    ADD COLUMN IF NOT EXISTS is_trial BOOLEAN NOT NULL DEFAULT FALSE;
