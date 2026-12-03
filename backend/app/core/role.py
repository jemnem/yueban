"""服务角色开关（spec: add-admin-portal-isolation，design D1/D3）。

单镜像双服务部署：同一份代码以 SERVICE_ROLE 环境变量区分运行形态——
- all（缺省）：挂载全部路由、允许后台任务——本地开发、docker compose、pytest 的模式；
- public：仅公开路由（catalog/play/oauth + 混合组 stats）——学生端服务；
- admin：仅管理路由（auth/lessons/review/ops 等 + 混合组）——管理端服务。

裁剪方式为「不挂载」：被裁掉的端点返回 404（FastAPI 无此路由），不泄露端点存在性。
"""
import os

VALID_ROLES = ("public", "admin", "all")


def service_role() -> str:
    """读取并校验 SERVICE_ROLE；未设置返回 'all'，非法值 fail-fast 阻止启动。"""
    raw = (os.getenv("SERVICE_ROLE") or "").strip().lower()
    if raw and raw not in VALID_ROLES:
        raise RuntimeError(f"SERVICE_ROLE 非法: {raw!r}（可选 {'/'.join(VALID_ROLES)}）")
    return raw or "all"


def role_includes(role: str, side: str) -> bool:
    """该角色是否包含指定侧（'public'/'admin'）的路由组。all 全包含。"""
    return role == "all" or role == side


def background_tasks_enabled() -> bool:
    """启动期后台任务（ops 洞察定时循环等）守卫：仅 all/admin 启动。

    双服务部署下 public 服务不得跑后台任务（防双跑）；all 是本地单进程模式，天然单实例。
    未来新增启动期任务 MUST 先过此守卫（design D3）。"""
    return service_role() in ("all", "admin")
