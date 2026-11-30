-- pipeline 数据原语 RPC（P2-B5b）：工序行原子 upsert + 失败联动产物状态。
-- 背景：REST 无跨语句事务；工序行 upsert 与「失败时 lesson 产物状态切换 +
-- 预约草稿收尾」必须由数据库单语句保证原子性。
-- 语义对齐 SQLA 路径（pipeline/runner._set/_fail、facts._stage、product_gate.fail_pending_reservation）：
--   status='running' → started_at=now(), finished_at=NULL（running 不保留旧结束时间）
--   其余 status        → finished_at=now()
--   output 为 NULL 时保留旧 output_json（重跑 running 不清产物）
--   error 截断 500 字符（与各 runner _set 的 error[:500] 口径一致）

CREATE OR REPLACE FUNCTION pipeline_stage_upsert(
  p_lesson_id text,
  p_stage int,
  p_status text,
  p_output jsonb DEFAULT NULL,
  p_error text DEFAULT '',
  p_retried int DEFAULT NULL
) RETURNS void AS $$
DECLARE
  v_id int;
BEGIN
  SELECT id INTO v_id FROM generation_tasks
   WHERE lesson_id = p_lesson_id AND stage = p_stage
   FOR UPDATE;
  IF v_id IS NULL THEN
    INSERT INTO generation_tasks
      (lesson_id, stage, status, output_json, error, retried, started_at, finished_at)
    VALUES
      (p_lesson_id, p_stage, p_status, p_output, left(p_error, 500),
       COALESCE(p_retried, 0),
       CASE WHEN p_status = 'running' THEN now() END,
       CASE WHEN p_status = 'running' THEN NULL ELSE now() END);
  ELSE
    UPDATE generation_tasks SET
      status = p_status,
      output_json = COALESCE(p_output, output_json),
      error = left(p_error, 500),
      retried = COALESCE(p_retried, retried),
      started_at = CASE WHEN p_status = 'running' THEN now() ELSE started_at END,
      finished_at = CASE WHEN p_status = 'running' THEN NULL ELSE now() END
    WHERE id = v_id;
  END IF;
END; $$ LANGUAGE plpgsql;


-- 阶段失败收尾（对齐 runner._fail / sandbox_runner._fail / script_runner._fail /
-- inquiry_runner._fail）：工序行标 failed + 产物状态联动。
-- p_product 为空或未知时只标工序（采集/事实抽取失败不动产物状态）。
--   产物 approved → 正式版保持可见，仅结束预约草稿（draft_json IS NULL 的
--     pending_review 行 → rejected，feedback_note 追加「生成失败: ...」）
--   其余状态      → 产物状态列置 failed
CREATE OR REPLACE FUNCTION pipeline_stage_fail(
  p_lesson_id text,
  p_stage int,
  p_product text,
  p_error text
) RETURNS void AS $$
DECLARE
  v_col text;
  v_status text;
  v_draft_id int;
  v_note text;
BEGIN
  PERFORM pipeline_stage_upsert(p_lesson_id, p_stage, 'failed', NULL, p_error);
  IF p_product IS NULL OR p_product = '' THEN
    RETURN;
  END IF;
  v_col := CASE p_product
    WHEN 'content' THEN 'status'
    WHEN 'sandbox' THEN 'sandbox_status'
    WHEN 'script'  THEN 'script_status'
    WHEN 'inquiry' THEN 'inquiry_status'
    ELSE NULL END;
  IF v_col IS NULL THEN
    RETURN;
  END IF;
  EXECUTE format('SELECT %I FROM lessons WHERE id = $1', v_col)
    INTO v_status USING p_lesson_id;
  IF v_status IS NULL THEN
    RETURN;  -- lesson 不存在：与 SQLA 路径「静默返回」一致
  END IF;
  IF v_status = 'approved' THEN
    SELECT id, feedback_note INTO v_draft_id, v_note FROM content_drafts
     WHERE lesson_id = p_lesson_id AND product = p_product
       AND status = 'pending_review' AND draft_json IS NULL
     ORDER BY id DESC LIMIT 1 FOR UPDATE;
    IF v_draft_id IS NOT NULL THEN
      v_note := CASE
        WHEN COALESCE(v_note, '') = '' THEN '生成失败: '
        ELSE v_note || ' | 生成失败: ' END || left(p_error, 200);
      UPDATE content_drafts
         SET status = 'rejected', feedback_note = v_note, decided_at = now()
       WHERE id = v_draft_id;
    END IF;
  ELSE
    EXECUTE format('UPDATE lessons SET %I = $1, updated_at = $2 WHERE id = $3', v_col)
      USING 'failed', now(), p_lesson_id;
  END IF;
END; $$ LANGUAGE plpgsql;
