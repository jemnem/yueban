-- ops-mvp1 动作链 RPC（spec: add-ops-cloudbase-track）：
-- 网关无跨语句事务，「归档让位 + 插卡」「采纳 + 落任务」「放弃 + 回 pending」「打回累轮」
-- 均为多步写，下沉数据库函数保证原子性（先例：pipeline_stage_upsert / approve_product）。
-- 全部幂等（CREATE OR REPLACE），可重复执行；表结构沿用 20261202150000_ops_mvp_tables.sql。
--
-- 书写与排查注记：20261202160000 / 20261202171000 两版云端 stmt#0 报 syntax error near ">"，
-- 真因是 ops_emit_insight 里 GET DIAGNOSTICS v = ROW_COUNT > 0（RHS 只能是诊断项，不能是表达式），
-- 已改为先取 v_rowcount = ROW_COUNT 再比较；本地 docker PG 验证 4 函数 CREATE FUNCTION 通过。

-- 归档命中的活跃卡 + 插入新 pending 卡
-- 返回 {"id": 新卡 id, "archived": 是否归档了旧活跃卡}
-- 部分唯一索引 ux_ops_insights_active 保证每键一张活跃卡
CREATE OR REPLACE FUNCTION public.ops_emit_insight(
    p_rule_key TEXT, p_rule_version INT, p_lesson_id TEXT, p_character_id TEXT,
    p_insight_type TEXT, p_window_start TIMESTAMPTZ, p_window_end TIMESTAMPTZ,
    p_window_days INT, p_evidence JSONB, p_llm_card JSONB, p_llm_used BOOLEAN,
    p_run_id INT
) RETURNS JSONB AS $$
DECLARE
    v_archived BOOLEAN := FALSE;
    v_new_id INT;
    v_rowcount BIGINT;
BEGIN
    UPDATE public.ops_insights
       SET status = 'archived', archived_at = now(), updated_at = now()
     WHERE rule_key = p_rule_key AND lesson_id = p_lesson_id AND character_id = p_character_id
       AND status IN ('pending', 'adopted');
    GET DIAGNOSTICS v_rowcount = ROW_COUNT;
    v_archived := v_rowcount > 0;
    INSERT INTO public.ops_insights
        (rule_key, rule_version, lesson_id, character_id, insight_type,
         window_start, window_end, window_days, evidence, llm_card, llm_used, status, run_id)
    VALUES
        (p_rule_key, p_rule_version, p_lesson_id, p_character_id, p_insight_type,
         p_window_start, p_window_end, p_window_days, COALESCE(p_evidence, '{}'::jsonb),
         p_llm_card, COALESCE(p_llm_used, FALSE), 'pending', p_run_id)
    RETURNING id INTO v_new_id;
    RETURN jsonb_build_object('id', v_new_id, 'archived', v_archived);
END; $$ LANGUAGE plpgsql;

-- 采纳：校验 + 插 generating 任务 + 洞察置 adopted（单事务）
-- 业务错误 RAISE 由存储层映射 409；返回新任务 id
CREATE OR REPLACE FUNCTION public.ops_adopt_insight(
    p_insight_id INT, p_revision_brief TEXT, p_baseline_rate DOUBLE PRECISION, p_now TIMESTAMPTZ
) RETURNS INT AS $$
DECLARE
    v_insight public.ops_insights%ROWTYPE;
    v_action_id INT;
BEGIN
    SELECT * INTO v_insight FROM public.ops_insights WHERE id = p_insight_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION '洞察不存在';
    END IF;
    IF v_insight.status = 'adopted' THEN
        RAISE EXCEPTION '该洞察已被采纳，勿重复操作';
    END IF;
    IF v_insight.status <> 'pending' THEN
        RAISE EXCEPTION '洞察当前状态 %，不可采纳', v_insight.status;
    END IF;
    IF v_insight.insight_type <> 'action' THEN
        RAISE EXCEPTION '观察卡不含修订指令，不可采纳';
    END IF;
    IF COALESCE(p_revision_brief, '') = '' THEN
        RAISE EXCEPTION '该卡无 AI 修订指令（纯数据卡），不可采纳';
    END IF;
    UPDATE public.ops_insights SET status = 'adopted', updated_at = p_now WHERE id = p_insight_id;
    INSERT INTO public.ops_actions
        (insight_id, lesson_id, character_id, product, revision_brief, status,
         baseline_rate, created_at, updated_at)
    VALUES
        (p_insight_id, v_insight.lesson_id, v_insight.character_id, 'script',
         p_revision_brief, 'generating', p_baseline_rate, p_now, p_now)
    RETURNING id INTO v_action_id;
    RETURN v_action_id;
END; $$ LANGUAGE plpgsql;

-- 放弃：任务置 abandoned；洞察在 adopted/archived 且无其他活跃卡占位时回 pending（防孤儿卡）
CREATE OR REPLACE FUNCTION public.ops_abandon_action(p_action_id INT, p_now TIMESTAMPTZ)
RETURNS TEXT AS $$
DECLARE
    v_action public.ops_actions%ROWTYPE;
    v_insight public.ops_insights%ROWTYPE;
    v_occupied BOOLEAN;
BEGIN
    SELECT * INTO v_action FROM public.ops_actions WHERE id = p_action_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION '任务不存在';
    END IF;
    IF v_action.status NOT IN ('generating', 'failed') THEN
        RAISE EXCEPTION '任务当前状态 %，不可放弃', v_action.status;
    END IF;
    UPDATE public.ops_actions SET status = 'abandoned', updated_at = p_now WHERE id = p_action_id;
    SELECT * INTO v_insight FROM public.ops_insights WHERE id = v_action.insight_id;
    IF FOUND AND v_insight.status IN ('adopted', 'archived') THEN
        SELECT EXISTS (
            SELECT 1 FROM public.ops_insights o
             WHERE o.rule_key = v_insight.rule_key AND o.lesson_id = v_insight.lesson_id
               AND o.character_id = v_insight.character_id
               AND o.status IN ('pending', 'adopted') AND o.id <> v_insight.id
        ) INTO v_occupied;
        IF NOT v_occupied THEN
            UPDATE public.ops_insights SET status = 'pending', updated_at = p_now
             WHERE id = v_insight.id;
        END IF;
    END IF;
    RETURN 'abandoned';
END; $$ LANGUAGE plpgsql;

-- 打回钩子：最新 reviewing 任务 review_round+1（>2 → failed）
-- 无对应任务静默返回空串；返回 'reviewing' | 'failed' | ''
CREATE OR REPLACE FUNCTION public.ops_bump_review_round(p_lesson_id TEXT, p_now TIMESTAMPTZ)
RETURNS TEXT AS $$
DECLARE
    v_action_id INT;
    v_round INT;
BEGIN
    SELECT id INTO v_action_id FROM public.ops_actions
     WHERE lesson_id = p_lesson_id AND product = 'script' AND status = 'reviewing'
     ORDER BY created_at DESC LIMIT 1;
    IF NOT FOUND THEN
        RETURN '';
    END IF;
    UPDATE public.ops_actions
       SET review_round = review_round + 1, updated_at = p_now
     WHERE id = v_action_id
    RETURNING review_round INTO v_round;
    IF v_round > 2 THEN
        UPDATE public.ops_actions
           SET status = 'failed',
               error = '审核打回 ' || v_round || ' 轮，超出上限，请人工处理'
         WHERE id = v_action_id;
        RETURN 'failed';
    END IF;
    RETURN 'reviewing';
END; $$ LANGUAGE plpgsql;
