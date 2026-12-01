-- 20261201: 看板热路径索引（与 alembic f3d5b7c91e42 对应，双轨 schema 保持一致）
-- dashboard 按 created_at 过滤+排序（play_sessions）、课件列表按 created_at 倒序（lessons）
CREATE INDEX IF NOT EXISTS ix_play_sessions_created_at ON play_sessions (created_at);
CREATE INDEX IF NOT EXISTS ix_lessons_created_at ON lessons (created_at);
