"""app_settings 表的 CloudBase PG REST 实现（config_store 的 cloudbase 驱动后端）。

与 SQLAlchemy 版语义对齐（backend/app/config_store._upsert）：
- updated_at 仅在插入时由 DB 默认值生成，更新时不触碰（保持既有行为）
- 无跨语句事务：先查后插/改存在理论竞态，但配置中心是低频单管理员操作，
  且 key 为主键——最坏情况是主键冲突报错，不会产生脏数据。P2 阶段如需
  严格 upsert，下沉为 RPC 函数（INSERT ... ON CONFLICT）。
"""
from . import client

TABLE = "app_settings"


def get_setting(key: str) -> str | None:
    rows = client.select(TABLE, filters={"key": f"eq.{key}"}, columns="value", limit=1)
    return rows[0]["value"] if rows else None


def list_keys() -> set[str]:
    """全部已落库的 key（对齐 SQLA 侧 s.query(AppSetting.key)，供配置页 db_override 标记）。"""
    rows = client.select(TABLE, columns="key")
    return {r["key"] for r in rows}


def set_setting(key: str, value: str | None) -> None:
    """value=None 删行（回落 .env 默认），否则写入/更新。"""
    if value is None:
        client.delete(TABLE, filters={"key": f"eq.{key}"})
        return
    exists = client.select(TABLE, filters={"key": f"eq.{key}"}, columns="key", limit=1)
    if exists:
        client.update(TABLE, filters={"key": f"eq.{key}"}, payload={"value": value})
    else:
        client.insert(TABLE, [{"key": key, "value": value}])
