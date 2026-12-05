-- ============================================================
-- 修复 2：user_identities 唯一约束为旧定义（20261205170000 的后续纠正）
--
-- 现象：20261205170000 应用后 bind_identity RPC 仍失败——42P10「no unique or
-- exclusion constraint matching the ON CONFLICT specification」。根因：云端旧表
-- 里已存在「同名」约束 uq_user_identities_pair，但定义是旧两列版
-- UNIQUE (anon_uuid, zhihu_user_id)；上一迁移按「约束名存在即跳过」被它骗过。
-- 本迁移强制按名删除后重建为三列版。幂等：DROP IF EXISTS + 重建。
-- ============================================================

ALTER TABLE user_identities DROP CONSTRAINT IF EXISTS uq_user_identities_pair;
ALTER TABLE user_identities
    ADD CONSTRAINT uq_user_identities_pair UNIQUE (anon_uuid, provider, zhihu_user_id);
