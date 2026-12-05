"""FastAPI 入口：纯 API（无界面），启动清理（选项 A）"""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import case, or_, select, text, update

from .api.deps import require_admin
from .config import settings
from .core.role import role_includes, service_role
from .db import SessionLocal  # init_db 供测试基座前台调用；服务启动迁移走 ctl.sh 的 alembic 步骤
from .models import GenerationTask, Lesson, utcnow
from .api.auth import router as auth_router
from .api.lessons import router as lessons_router
from .api.sandbox import router as sandbox_router
from .api.script import router as script_router
from .api.inquiry import router as inquiry_lessons_router, inquiry_router
from .api.review import router as review_router
from .api.stats import router as stats_router
from .api.settings import router as settings_router
from .api.catalog import router as catalog_router
from .api.play import router as play_router
from .api.oauth import router as oauth_router
from .api.ops import router as ops_router  # 运营中心（ops-mvp1）

@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """启动校验与清理（原 on_event("startup")，FastAPI 已弃用该方式）。

    校验失败抛 RuntimeError 阻止启动（fail-closed，与旧行为一致）；无 shutdown 资源需释放。
    注意：双服务部署（SERVICE_ROLE=public/admin）下，启动期后台任务 MUST 经
    core.role.background_tasks_enabled() 守卫，仅 admin/all 角色启动（防双跑，design D3）。
    """
    # 密钥校验对所有 driver 生效（settings_secret 参与 nonce/OAuth state 的 HMAC 签名，
    # 空密钥时签名可离线伪造）——必须放在 driver 分支之前，任何轨都不可跳过
    if not settings.admin_password_hash or not settings.admin_password_salt:
        raise RuntimeError("ADMIN_PASSWORD_HASH/ADMIN_PASSWORD_SALT 未配置（backend/.env 设置后重启）")
    if not settings.settings_secret:
        raise RuntimeError("SETTINGS_SECRET 未配置（Fernet key，生成：python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\"）")
    if settings.db_driver == "cloudbase":
        if not settings.cloudbase_env_id or not settings.cloudbase_api_key:
            raise RuntimeError(
                "DB_DRIVER=cloudbase 需配置 CLOUDBASE_ENV_ID / CLOUDBASE_API_KEY"
            )
    else:
        if not settings.database_url or settings.database_url.startswith("sqlite"):
            raise RuntimeError(
                "DATABASE_URL 未配置或仍指向 SQLite（模型已 JSONB 化，仅支持 PostgreSQL）。"
                "前置：docker compose up -d db，并在 backend/.env 配置 postgresql+psycopg:// 连接串"
            )
        # schema 迁移已移出 uvicorn 生命周期（alembic 在 lifespan 中有死锁，且迁移本属部署步骤）：
        # 由 ctl.sh 在 uvicorn 之前执行 `alembic upgrade head`；测试基座（conftest）前台调用 init_db。
        cleanup_interrupted_tasks()
    yield


def healthz() -> dict[str, str]:
    """云托管健康检查：确认进程存活且数据库可达（不挂登录墙）。"""
    if settings.db_driver == "cloudbase":
        from .storage_cb import client

        client.select("app_settings", columns="key", limit=1)  # 网关探活
    else:
        with SessionLocal() as s:
            s.execute(text("SELECT 1"))
    return {"status": "ok"}


def create_app() -> FastAPI:
    """应用工厂（spec: add-admin-portal-isolation，design D1/D2）：
    按 SERVICE_ROLE 挂载路由组——单镜像双服务部署（xueban-public-api / xueban-admin-api）
    与本地全量模式共用此工厂。被裁剪的组不挂载（端点 404，不泄露存在性）。"""
    application = FastAPI(title="知乎学伴 API", version="0.1.0", lifespan=lifespan)

    # 未处理异常守卫（必须先于 CORS add_middleware——Starlette 后加者为外层，
    # 守卫处于 CORS 内层时其兜底 500 响应才会被 CORS 中间件补全响应头）：
    # 路由抛出的未处理异常若走 Starlette 最外层 ServerErrorMiddleware，返回裸 500
    # 不带 CORS 头，浏览器一律表现为「Failed to fetch」（2026-12-05 email_login
    # 云端 bind_identity RPC 缺失故障根因）。守卫在这里兜住，JSON 500 经 CORS
    # 中间件补全响应头，前端可读、可排查。
    import logging

    from fastapi.responses import JSONResponse

    logger = logging.getLogger("xueban.unhandled")

    class UnhandledGuardMiddleware:
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope["type"] != "http":
                return await self.app(scope, receive, send)
            try:
                await self.app(scope, receive, send)
            except Exception:
                logger.exception("unhandled: %s %s", scope.get("method"), scope.get("path"))
                resp = JSONResponse({"detail": "服务开小差了，请稍后重试"}, status_code=500)
                try:
                    await resp(scope, receive, send)
                except Exception:
                    logger.exception("guard fallback response failed (response already started)")

    application.add_middleware(UnhandledGuardMiddleware)

    # CORS：仅当 CORS_ORIGINS 非空时挂载。云托管 cbrgw 网关层按 Web 安全域名白名单
    # 自答预检并追加 allow-origin；FastAPI 再叠加会变重复值（浏览器拒绝）。实测（2026-12-05）：
    # 白名单内 Origin 的预检/实际响应均由 cbrgw 补头，本中间件保持挂载（本地 dev 用）。
    if settings.cors_origin_list:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    role = service_role()

    # ---- 公开组（学生端服务形态的一部分）----
    if role_includes(role, "public"):
        # 玩家门户公开端点（spec: public-catalog）：不挂管理墙
        application.include_router(catalog_router)
        application.include_router(play_router)
        # 知乎 OAuth（P1 功能位）：start/callback/logout 公开（spec: zhihu-oauth）
        application.include_router(oauth_router)
        # 邮箱验证码登录（spec: email-otp-login）：login 公开（凭据校验在端点内 fail closed）
        from .api.auth_email import router as auth_email_router
        application.include_router(auth_email_router)
        # 「我的」页聚合（spec: add-account-profile-progress）：summary 匿名可达，profile 端点内 fail closed
        from .api.me import router as me_router
        application.include_router(me_router)
    # ---- 混合组（stats：beacon 公开上报，dashboard 在 stats.py 内自带 require_admin）----
    # 双形态均挂载：public 服务要 beacon，admin 服务要 dashboard
    application.include_router(stats_router, prefix="/api/stats")
    # ---- 管理组（管理端服务形态的一部分）----
    if role_includes(role, "admin"):
        # auth router 公开注册（login 公开；logout 在 auth.py 内单独挂 require_admin）
        application.include_router(auth_router)
        # 管理端 router 全部挂登录墙；玩家侧端点（share/stats beacon）保持公开
        application.include_router(lessons_router, dependencies=[Depends(require_admin)])
        application.include_router(sandbox_router, dependencies=[Depends(require_admin)])
        application.include_router(script_router, dependencies=[Depends(require_admin)])
        application.include_router(inquiry_lessons_router, dependencies=[Depends(require_admin)])
        application.include_router(inquiry_router, dependencies=[Depends(require_admin)])
        # 产物级审核（spec: product-review-gate）：挂管理墙
        application.include_router(review_router, dependencies=[Depends(require_admin)])
        # 配置中心：GET/PUT /api/settings，挂登录墙
        application.include_router(settings_router, prefix="/api/settings", dependencies=[Depends(require_admin)])
        # 运营中心（ops-mvp1）：洞察运行/采纳动作链，挂管理墙（运营域仅 SQLA 轨）
        application.include_router(ops_router, prefix="/api/ops", dependencies=[Depends(require_admin)])

    application.add_api_route("/healthz", healthz, include_in_schema=False)
    return application


app = create_app()


def cleanup_interrupted_tasks() -> None:
    """启动清理（选项 A）：不续跑——中断任务标 failed，老师重新生成。

    多 worker 安全（postgres-storage 规格）：running 仅在 started_at 超过 30 分钟（判定为崩溃残留）时
    才标 failed，不误杀其他 worker 正在执行的任务；pending 从未起跑、无人认领，无条件标 failed。"""
    stale_cutoff = utcnow() - timedelta(minutes=30)
    with SessionLocal() as s:
        interrupted = s.scalars(
            update(GenerationTask)
            .where(or_(
                GenerationTask.status == "pending",
                (GenerationTask.status == "running")
                & or_(GenerationTask.started_at.is_(None), GenerationTask.started_at < stale_cutoff),
            ))
            .values(status="failed", error="restarted")
            .returning(GenerationTask.lesson_id)
        ).all()
        if interrupted:
            s.execute(
                update(Lesson)
                .where(Lesson.id.in_(set(interrupted)), Lesson.status == "generating")
                .values(status="failed")
            )
            # 附属产物同理（GenerationTask 统一恢复已覆盖 400 段任务，这里只同步 lesson 级状态，
            # 否则 script_status/sandbox_status 卡在 generating、POST 永远 409）
            s.execute(
                update(Lesson)
                .where(Lesson.id.in_(set(interrupted)), Lesson.script_status == "generating")
                .values(script_status="failed")
            )
            s.execute(
                update(Lesson)
                .where(Lesson.id.in_(set(interrupted)), Lesson.sandbox_status == "generating")
                .values(sandbox_status="failed")
            )
        s.commit()
    cleanup_orphan_generating_lessons()


def cleanup_orphan_generating_lessons() -> None:
    """阶段间隙崩溃盲区（P1-4）：全部工序行已 done（崩溃发生在两阶段之间）时，interrupted 为空，
    lesson 级 generating 无人回收 → 重试永远 409。此处对"无任何在跑工序（30 分钟窗内）却仍标
    generating"的 lesson 无条件标 failed——多 worker 下在跑任务有 30 分钟内的 running 行，不受影响。"""
    with SessionLocal() as s:
        stuck = s.scalars(
            select(Lesson.id).where(
                or_(
                    Lesson.status == "generating",
                    Lesson.script_status == "generating",
                    Lesson.sandbox_status == "generating",
                    Lesson.inquiry_status == "generating",
                ),
                ~Lesson.id.in_(
                    select(GenerationTask.lesson_id).where(
                        GenerationTask.status == "running",
                        GenerationTask.started_at.isnot(None),
                        GenerationTask.started_at >= utcnow() - timedelta(minutes=30),
                    )
                ),
            )
        ).all()
        if stuck:
            s.execute(
                update(Lesson).where(Lesson.id.in_(set(stuck))).values(
                    status=case((Lesson.status == "generating", "failed"), else_=Lesson.status),
                    script_status=case((Lesson.script_status == "generating", "failed"), else_=Lesson.script_status),
                    sandbox_status=case((Lesson.sandbox_status == "generating", "failed"), else_=Lesson.sandbox_status),
                    inquiry_status=case((Lesson.inquiry_status == "generating", "failed"), else_=Lesson.inquiry_status),
                )
            )
        s.commit()


# 前后端分离：后端纯 API；前端界面在 Vite（5173，dev 代理 /api）
# 构建产物部署方式 V1 再定（不挂载在 API 上）
