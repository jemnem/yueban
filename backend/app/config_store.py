"""配置中心存储层（任务 3，B 方案）：DB 覆盖值优先，无值回落 .env（settings 属性）。

密钥类配置 Fernet 加密落库（app_settings 表里永远没有明文）；
int 类字段统一存字符串、读出转 int（回落时 getattr 已是 int，类型统一）。
读配置只在请求/生成时发生 → 改完即生效，无需重启。
"""
from cryptography.fernet import Fernet
from sqlalchemy.orm import Session

from .config import settings
from .db import SessionLocal
from .models import AppSetting
from .models import utcnow as _utcnow

# 密钥类：加密落库，GET 只回掩码（预留项进来时在此加一行）
SECRET_KEYS = frozenset({"llm_api_key", "zhihu_access_secret", "zhihu_oauth_app_key"})
# int 类：落库存字符串，读出统一 int
INT_KEYS = frozenset({"llm_timeout", "llm_stream_timeout", "zhihu_quota", "max_concurrent_generations"})
# 白名单（与 config.py 字段逐一核对，不含自举/安全项如 admin_*/database_url）
CONFIG_KEYS = frozenset({
    "llm_base_url", "llm_api_key", "llm_model", "llm_models_json", "llm_thinking",
    "llm_timeout", "llm_stream_timeout",
    "zhihu_api_base_url", "zhihu_access_secret", "zhihu_quota",
    "zhihu_oauth_app_id", "zhihu_oauth_app_key", "zhihu_oauth_redirect_uri",
    "max_concurrent_generations",
})

_fernet: Fernet | None = None  # 惰性初始化（首次用时才构造）


def _get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        _fernet = Fernet(settings.settings_secret.encode())
    return _fernet


def _rest_store():
    """cloudbase 驱动后端（延迟导入：sqlalchemy 驱动下不加载 httpx）"""
    from .storage_cb import settings_store

    return settings_store


def _get_db_value(key: str) -> str | None:
    """DB 覆盖值原始密文/明文（按 db_driver 分发；feature/cloudbase-pg）"""
    if settings.db_driver == "cloudbase":
        return _rest_store().get_setting(key)
    with SessionLocal() as s:
        row = s.get(AppSetting, key)
        return row.value if row else None


def _set_db_value(key: str, value: str | None) -> None:
    """写/删 DB 覆盖值（value=None 删行；按 db_driver 分发）"""
    if settings.db_driver == "cloudbase":
        _rest_store().set_setting(key, value)
        return
    with SessionLocal() as s:
        if value is None:
            row = s.get(AppSetting, key)
            if row:
                s.delete(row)
        else:
            _upsert(s, key, value)
        s.commit()


def _upsert(s: Session, key: str, value: str) -> None:
    row = s.get(AppSetting, key)
    if row:
        row.value = value
    else:
        s.add(AppSetting(key=key, value=value, updated_at=_utcnow()))


def get_config(key: str):
    """取值优先级（运维覆盖模型，用户决策 2026-11-28）：
    环境变量(非空，仅 str/secret 键) > DB 覆盖值 > 默认。
    env 是运维的覆盖/调试通道；.env 里这些项默认为空，平时配置页填的 DB 值生效。
    INT 键无"空"状态，维持 DB 覆盖 > 默认（数值旋钮以配置页为准）。"""
    env_val = getattr(settings, key)
    if key not in INT_KEYS and env_val:
        return env_val  # env 覆盖：运维通过 .env 强制指定（调试/管理）
    raw = _get_db_value(key)
    if raw is None:
        return int(env_val) if key in INT_KEYS else env_val
    if key in SECRET_KEYS:
        raw = _get_fernet().decrypt(raw.encode()).decode()
    return int(raw) if key in INT_KEYS else raw


def set_config(key: str, value) -> None:
    """写入覆盖值（密钥加密、int 存字符串）；value=None 删行 → 回落 env 默认。"""
    if key not in CONFIG_KEYS:
        raise KeyError(key)
    if value is None:
        _set_db_value(key, None)
    elif key in SECRET_KEYS:
        _set_db_value(key, _get_fernet().encrypt(value.encode()).decode())
    else:
        _set_db_value(key, str(value))
