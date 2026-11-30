-- 目录页聚合查询下沉（P2-B2，feature/cloudbase-pg）：
-- PostgREST 无 group by 聚合原语，统计类查询一律建 RPC 函数。

-- 课件总数（api/lessons.py list_lessons 的 truncated 判定）
CREATE OR REPLACE FUNCTION lesson_count() RETURNS integer AS $$
    SELECT count(*)::integer FROM lessons;
$$ LANGUAGE sql;

-- 各课件的已审核 AI 观点数（api/catalog.py _inquiry_card_counts，一次聚合避免 N+1）；
-- 仅返回计数 >0 的行，缺失 = 0
CREATE OR REPLACE FUNCTION approved_ai_inquiry_counts(p_lesson_ids text[])
RETURNS TABLE (lesson_id text, cnt bigint) AS $$
    SELECT lesson_id, count(*) AS cnt
    FROM inquiry_cards
    WHERE lesson_id = ANY(p_lesson_ids) AND origin = 'ai' AND status = 'approved'
    GROUP BY lesson_id;
$$ LANGUAGE sql;
