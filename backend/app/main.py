"""FastAPI 入口：纯 API（无界面），启动清理（选项 A）"""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import case, or_, select, text, update

from .api.deps import require_admin
from .config import settings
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


app = FastAPI(title="知乎学伴 API", version="0.1.0", lifespan=lifespan)
# CORS：仅当 CORS_ORIGINS 非空时挂载。云托管走 HTTP 网关时网关自身会加 allow-origin，
# 再叠加中间件的头会变成重复值（逗号拼接），浏览器直接拒绝（Failed to fetch）——
# 因此云端 EnvParams 置空 CORS_ORIGINS，交给网关；本地 dev 保留默认 5173/5174。
if settings.cors_origin_list:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
    )
# auth router 公开注册（login 公开；logout 在 auth.py 内单独挂 require_admin）
app.include_router(auth_router)
# 管理端 router 全部挂登录墙；玩家侧端点（share/stats beacon，任务 2 建）保持公开
app.include_router(lessons_router, dependencies=[Depends(require_admin)])
app.include_router(sandbox_router, dependencies=[Depends(require_admin)])
app.include_router(script_router, dependencies=[Depends(require_admin)])
app.include_router(inquiry_lessons_router, dependencies=[Depends(require_admin)])
app.include_router(inquiry_router, dependencies=[Depends(require_admin)])
# 产物级审核（spec: product-review-gate）：挂管理墙
app.include_router(review_router, dependencies=[Depends(require_admin)])
# stats：session 公开上报（墙在 stats.py 内只挂 dashboard）；玩家侧 beacon 不拦
app.include_router(stats_router, prefix="/api/stats")
# 配置中心（任务 3）：GET/PUT /api/settings，挂登录墙
app.include_router(settings_router, prefix="/api/settings", dependencies=[Depends(require_admin)])
# 玩家门户公开端点（spec: public-catalog）：不挂管理墙
app.include_router(catalog_router)
app.include_router(play_router)
# 知乎 OAuth（P1 功能位）：start/callback/logout 公开（spec: zhihu-oauth）
app.include_router(oauth_router)
# 运营中心（ops-mvp1）：洞察运行/采纳动作链，挂管理墙（运营域仅 SQLA 轨）
app.include_router(ops_router, prefix="/api/ops", dependencies=[Depends(require_admin)])


@app.get("/healthz", include_in_schema=False)
def healthz() -> dict[str, str]:
    """云托管健康检查：确认进程存活且数据库可达（不挂登录墙）。"""
    if settings.db_driver == "cloudbase":
        from .storage_cb import client

        client.select("app_settings", columns="key", limit=1)  # 网关探活
    else:
        with SessionLocal() as s:
            s.execute(text("SELECT 1"))
    return {"status": "ok"}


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
