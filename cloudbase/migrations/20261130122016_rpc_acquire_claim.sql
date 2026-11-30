-- 采集哨兵原子抢占（P2-B5b）：acquire 端点 stage=299 哨兵行。
-- 对齐 SQLA 路径（api/lessons.acquire）：先清超时残留哨兵（started_at < now()-cutoff），
-- 再 INSERT ... ON CONFLICT (lesson_id, stage) DO NOTHING——并发双触发只有一个成功。
-- RETURNS boolean：true=抢占成功；false=已被占用（409）。

CREATE OR REPLACE FUNCTION acquire_claim(
  p_lesson_id text,
  p_cutoff_minutes int DEFAULT 30
) RETURNS boolean AS $$
DECLARE
  v_id int;
BEGIN
  DELETE FROM generation_tasks
   WHERE lesson_id = p_lesson_id AND stage = 299
     AND started_at IS NOT NULL
     AND started_at < now() - (p_cutoff_minutes || ' minutes')::interval;
  INSERT INTO generation_tasks (lesson_id, stage, status, started_at)
  VALUES (p_lesson_id, 299, 'running', now())
  ON CONFLICT (lesson_id, stage) DO NOTHING
  RETURNING id INTO v_id;
  RETURN v_id IS NOT NULL;
END; $$ LANGUAGE plpgsql;
