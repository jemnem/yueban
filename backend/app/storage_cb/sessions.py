"""admin_sessions / user_identities 的 CloudBase PG REST 实现（P2-B1）。

对应 SQLAlchemy 路径：api/deps.py、api/auth.py、api/oauth.py。
REST 返回 JSON（timestamptz 为 ISO 字符串），会话校验在 Python 侧比较；
UserIdentity 绑定走 RPC bind_identity（幂等，唯一约束兜底并发双绑定）。
"""
from datetime import datetime, timezone

from . import client

SESSIONS = "admin_sessions"
IDENTITIES = "user_identities"


def _parse_ts(raw: str) -> datetime:
    """网关 timestamptz → aware UTC datetime（容忍缺 T/缺偏移的 PG 渲染变体）。"""
    txt = raw.replace(" ", "T")
    dt = datetime.fromisoformat(txt)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def session_valid(token: str, kind: str) -> bool:
    """token 存在且 kind 匹配且未过期（对齐 deps._require_kind 语义）。"""
    rows = client.select(SESSIONS, filters={"token": f"eq.{token}"},
                         columns="kind,expires_at", limit=1)
    if not rows or rows[0]["kind"] != kind:
        return False
    return _parse_ts(rows[0]["expires_at"]) > datetime.now(timezone.utc)


def create_session(*, token: str, kind: str, created_at: datetime, expires_at: datetime) -> None:
    """落库会话行（token 由调用方生成并返回给客户端，与 SQLA 路径一致）。"""
    client.insert(SESSIONS, [{
        "token": token,
        "kind": kind,
        "created_at": created_at.isoformat(),
        "expires_at": expires_at.isoformat(),
    }])


def delete_session(token: str) -> None:
    """撤销会话（auth.logout / oauth.logout；行不存在时静默成功，对齐 SQLA 路径）。"""
    client.delete(SESSIONS, filters={"token": f"eq.{token}"})


def bind_identity(*, anon_uuid: str, zhihu_user_id: str, bound_at: datetime,
                  provider: str = "zhihu") -> None:
    """幂等绑定（RPC：ON CONFLICT DO NOTHING，并发双绑定安全）。"""
    from ..models import uid  # uid 与 SQLAlchemy 模型同源，仅取 id 生成器

    client.rpc("bind_identity", {
        "p_id": uid(),
        "p_anon_uuid": anon_uuid,
        "p_provider": provider,
        "p_zhihu_user_id": zhihu_user_id,
        "p_bound_at": bound_at.isoformat(),
    })
