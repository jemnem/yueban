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
CREATE OR REPLACE FUNCTION bind_identity(p_id text, p_anon_uuid text,
                                         p_zhihu_user_id text, p_bound_at timestamptz)
RETURNS void AS $$
    INSERT INTO user_identities (id, anon_uuid, zhihu_user_id, bound_at)
    VALUES (p_id, p_anon_uuid, p_zhihu_user_id, p_bound_at)
    ON CONFLICT (anon_uuid, zhihu_user_id) DO NOTHING;
$$ LANGUAGE sql;
