-- SERIAL 序列复位（数据搬迁收尾）：业务数据带显式 id 迁入后，序列仍停在 1，
-- 新增行会与已迁入的 id 冲突。按各表当前 max(id) 复位：
--   max > 0 → setval(seq, max, true)（下一值 = max+1）
--   空 表   → setval(seq, 1, false)（下一值 = 1）

SELECT setval(pg_get_serial_sequence('sources', 'id'),
              GREATEST(COALESCE((SELECT MAX(id) FROM sources), 1), 1),
              COALESCE((SELECT MAX(id) FROM sources), 0) > 0);
SELECT setval(pg_get_serial_sequence('generation_tasks', 'id'),
              GREATEST(COALESCE((SELECT MAX(id) FROM generation_tasks), 1), 1),
              COALESCE((SELECT MAX(id) FROM generation_tasks), 0) > 0);
SELECT setval(pg_get_serial_sequence('artifacts', 'id'),
              GREATEST(COALESCE((SELECT MAX(id) FROM artifacts), 1), 1),
              COALESCE((SELECT MAX(id) FROM artifacts), 0) > 0);
SELECT setval(pg_get_serial_sequence('llm_usage', 'id'),
              GREATEST(COALESCE((SELECT MAX(id) FROM llm_usage), 1), 1),
              COALESCE((SELECT MAX(id) FROM llm_usage), 0) > 0);
SELECT setval(pg_get_serial_sequence('content_drafts', 'id'),
              GREATEST(COALESCE((SELECT MAX(id) FROM content_drafts), 1), 1),
              COALESCE((SELECT MAX(id) FROM content_drafts), 0) > 0);
