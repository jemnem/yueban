-- 审核闸门原子操作下沉（P2-B4，feature/cloudbase-pg）：
-- approve 跨 content_drafts + lessons 两表（草稿 → 正式列 + rev 盖章 + 草稿留档），
-- reject 涉及草稿状态 + 正式列流转 + 预约草稿插入——PostgREST 无跨语句事务，
-- 均由数据库单事务保证；后端经 /v1/rdb/rest/rpc/<fn> 调用。
-- p_rev（素材版本）由后端 Python 侧计算（sources id 集 + facts_rev 的 SHA1 前缀），
-- 保持与 pipeline/materials.material_rev 同一算法，避免在 SQL 里复制哈希逻辑。
-- 错误码约定（后端映射 400）：no_pending_draft / still_generating / unknown_product。

CREATE OR REPLACE FUNCTION approve_product(p_lesson_id text, p_product text,
                                           p_rev text, p_now timestamptz)
RETURNS timestamptz AS $$
DECLARE
    d record;
BEGIN
    IF p_product NOT IN ('content','sandbox','script','inquiry') THEN
        RAISE EXCEPTION 'unknown_product';
    END IF;
    SELECT id, draft_json INTO d FROM content_drafts
        WHERE lesson_id = p_lesson_id AND product = p_product
          AND status = 'pending_review'
        ORDER BY id DESC LIMIT 1 FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'no_pending_draft'; END IF;
    IF d.draft_json IS NULL THEN RAISE EXCEPTION 'still_generating'; END IF;
    UPDATE content_drafts SET status = 'approved', decided_at = p_now WHERE id = d.id;
    IF p_product = 'content' THEN
        UPDATE lessons SET content_json = d.draft_json, status = 'approved',
               content_rev = p_rev, updated_at = p_now WHERE id = p_lesson_id;
    ELSIF p_product = 'sandbox' THEN
        UPDATE lessons SET sandbox_json = d.draft_json, sandbox_status = 'approved',
               sandbox_rev = p_rev, updated_at = p_now WHERE id = p_lesson_id;
    ELSIF p_product = 'script' THEN
        UPDATE lessons SET script_json = d.draft_json, script_status = 'approved',
               script_rev = p_rev, updated_at = p_now WHERE id = p_lesson_id;
    ELSE
        UPDATE lessons SET inquiry_json = d.draft_json, inquiry_status = 'approved',
               inquiry_rev = p_rev, updated_at = p_now WHERE id = p_lesson_id;
    END IF;
    RETURN p_now;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION reject_product(p_lesson_id text, p_product text,
                                          p_note text, p_now timestamptz)
RETURNS text AS $$
DECLARE
    d record;
    st text;
BEGIN
    IF p_product NOT IN ('content','sandbox','script','inquiry') THEN
        RAISE EXCEPTION 'unknown_product';
    END IF;
    SELECT id INTO d FROM content_drafts
        WHERE lesson_id = p_lesson_id AND product = p_product
          AND status = 'pending_review'
        ORDER BY id DESC LIMIT 1 FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'no_pending_draft'; END IF;
    UPDATE content_drafts SET status = 'rejected', feedback_note = p_note,
           decided_at = p_now WHERE id = d.id;
    SELECT CASE p_product WHEN 'content' THEN status
                          WHEN 'sandbox' THEN sandbox_status
                          WHEN 'script'  THEN script_status
                          ELSE inquiry_status END
      INTO st FROM lessons WHERE id = p_lesson_id;
    IF COALESCE(st, '') = 'approved' THEN
        -- 已通过产物驳回：旧版保持可见可玩，插入预约草稿表征「新版在途」
        INSERT INTO content_drafts (lesson_id, product, draft_json, status,
                                    feedback_note, created_at)
        VALUES (p_lesson_id, p_product, NULL, 'pending_review', p_note, p_now);
        UPDATE lessons SET updated_at = p_now WHERE id = p_lesson_id;
        RETURN 'reserved';
    END IF;
    -- 未过审产物驳回：置 generating，等待重新生成
    UPDATE lessons SET
        updated_at     = p_now,
        status         = CASE WHEN p_product = 'content'  THEN 'generating' ELSE status END,
        sandbox_status = CASE WHEN p_product = 'sandbox'  THEN 'generating' ELSE sandbox_status END,
        script_status  = CASE WHEN p_product = 'script'   THEN 'generating' ELSE script_status END,
        inquiry_status = CASE WHEN p_product = 'inquiry'  THEN 'generating' ELSE inquiry_status END
    WHERE id = p_lesson_id;
    RETURN 'generating';
END;
$$ LANGUAGE plpgsql;
