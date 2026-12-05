"""回归测试：API 路由表快照——防止拆分/重构后 URL 或 HTTP 方法漂移（不发请求，只断言路由表）"""
from app.main import app


def _routes() -> set[tuple[str, str]]:
    schema = app.openapi()
    return {(m.upper(), p) for p, ops in schema["paths"].items() for m in ops}


def test_route_table():
    expected = {
        # 课件域（lessons.py）
        ("POST", "/api/lessons"),
        ("GET", "/api/lessons"),
        ("PATCH", "/api/lessons/{lesson_id}"),
        ("DELETE", "/api/lessons/{lesson_id}"),
        ("GET", "/api/lessons/{lesson_id}"),
        ("POST", "/api/lessons/{lesson_id}/acquire"),
        ("GET", "/api/lessons/{lesson_id}/acquire"),
        ("POST", "/api/lessons/{lesson_id}/acquire/recheck"),
        ("POST", "/api/lessons/{lesson_id}/facts/extract"),
        ("GET", "/api/lessons/{lesson_id}/sources"),
        ("GET", "/api/lessons/{lesson_id}/sources/excluded"),
        ("POST", "/api/lessons/{lesson_id}/sources/custom"),
        ("GET", "/api/lessons/{lesson_id}/sources/{source_id}/fulltext"),
        ("PATCH", "/api/lessons/{lesson_id}/sources/{source_id}/exclude"),
        ("POST", "/api/lessons/{lesson_id}/generate"),
        ("PATCH", "/api/lessons/{lesson_id}/sections/{no}"),
        # 沙盘域（sandbox.py）
        ("POST", "/api/lessons/{lesson_id}/sandbox"),
        ("GET", "/api/lessons/{lesson_id}/sandbox"),
        # 剧本杀域（script.py）
        ("POST", "/api/lessons/{lesson_id}/script"),
        ("GET", "/api/lessons/{lesson_id}/script"),
        ("POST", "/api/lessons/{lesson_id}/script/review"),
        # 深度探究域（inquiry.py）
        ("POST", "/api/lessons/{lesson_id}/inquiry"),
        ("GET", "/api/lessons/{lesson_id}/inquiry"),
        ("POST", "/api/lessons/{lesson_id}/inquiry/cards"),
        ("GET", "/api/lessons/{lesson_id}/inquiry/analyze/stream"),
        ("GET", "/api/lessons/{lesson_id}/inquiry/analyses"),
        ("POST", "/api/lessons/{lesson_id}/inquiry/analyses/{card_id}/approve"),
        ("POST", "/api/lessons/{lesson_id}/inquiry/analyses/{card_id}/reject"),
        ("DELETE", "/api/lessons/{lesson_id}/inquiry/analyses/{card_id}"),
        ("POST", "/api/lessons/{lesson_id}/inquiry/stances"),
        ("DELETE", "/api/lessons/{lesson_id}/inquiry/stances/{stance_name}"),
        ("GET", "/api/inquiry/cards/{card_id}"),
        # 管理端认证（auth.py）
        ("POST", "/api/auth/login"),
        ("POST", "/api/auth/logout"),
        # 玩家门户（catalog/play/oauth，spec: public-catalog / zhihu-oauth）
        ("GET", "/api/catalog"),
        ("GET", "/api/play/{lesson_id}"),
        ("GET", "/api/play/progress"),
        ("GET", "/api/oauth/start"),
        ("GET", "/api/oauth/callback"),
        ("POST", "/api/oauth/logout"),
        ("POST", "/api/auth/email/login"),
        # 「我的」页聚合（me.py，spec: add-account-profile-progress）
        ("GET", "/api/me/summary"),
        ("GET", "/api/me/profile"),
        ("PUT", "/api/me/profile"),
        ("PATCH", "/api/lessons/{lesson_id}/publish"),
        # 统计埋点（stats.py）
        ("POST", "/api/stats/session"),
        ("GET", "/api/stats/dashboard"),
        # 配置中心（settings.py，任务 3）
        ("GET", "/api/settings"),
        ("PUT", "/api/settings"),
        ("POST", "/api/settings/test/llm"),
        ("POST", "/api/settings/test/zhihu"),
        # 分支画布（script.py，spec: add-script-branch-canvas）
        ("PUT", "/api/lessons/{lesson_id}/script/canvas"),
        ("POST", "/api/lessons/{lesson_id}/script/canvas/draft-act"),
        # 产物级审核（review.py，spec: product-review-gate）
        ("GET", "/api/review/{lesson_id}/products"),
        ("GET", "/api/review/{lesson_id}/workbench"),
        ("GET", "/api/review/{lesson_id}/progress"),
        ("POST", "/api/review/{lesson_id}/regenerate-all"),
        ("POST", "/api/review/{lesson_id}/{product}/approve"),
        ("POST", "/api/review/{lesson_id}/{product}/reject"),
        ("POST", "/api/review/{lesson_id}/{product}/regenerate"),
        ("POST", "/api/review/{lesson_id}/{product}/withdraw"),
        # 主题描述（lessons.py，门户卡片/详情介绍）
        ("POST", "/api/lessons/{lesson_id}/description/generate"),
        # 门户深度探究（play.py，完局门禁）
        ("GET", "/api/play/{lesson_id}/inquiry"),
        ("GET", "/api/play/{lesson_id}/inquiry/analyses"),
        ("GET", "/api/play/{lesson_id}/inquiry/analyze/stream"),
        ("GET", "/api/play/inquiry/cards/{card_id}"),
        # 运营中心（ops.py，ops-mvp1）
        ("GET", "/api/ops/overview"),
        ("GET", "/api/ops/board"),
        ("POST", "/api/ops/run"),
        ("GET", "/api/ops/insights"),
        ("DELETE", "/api/ops/insights/{insight_id}"),
        ("POST", "/api/ops/insights/{insight_id}/adopt"),
        ("POST", "/api/ops/insights/{insight_id}/reject"),
        ("POST", "/api/ops/insights/{insight_id}/dismiss"),
        ("GET", "/api/ops/actions"),
        ("POST", "/api/ops/actions/{action_id}/retry"),
        ("POST", "/api/ops/actions/{action_id}/abandon"),
    }
    actual = _routes()
    assert actual == expected, (
        f"路由漂移！缺失: {sorted(expected - actual)}，新增: {sorted(actual - expected)}"
    )
