"""本地 PG → CloudBase PG 业务数据搬迁（feature/cloudbase-pg，一次性脚本）。

方向：SQLAlchemy 直连读本地 → storage_cb REST 网关批量写 CloudBase。
- 保留全部主键与外键值（SERIAL 表的显式 id 一并写入，序列随后由
  applyMigration 的 setval 迁移复位）
- JSONB 列原样传递（网关原生支持嵌套对象）
- app_settings 的密文（Fernet）原样复制：SETTINGS_SECRET 不变即可解密
- 跳过 admin_sessions：登录会话是本机临时凭据，跨环境复制无意义，重新登录即可
- 幂等保护：目标表非空且未传 --wipe 时拒绝执行（quota_counters 例外，先清探针）

用法：cd backend && .venv/bin/python scripts/migrate_data_to_cloudbase.py [--wipe]
前置：本地 PG 在跑（DATABASE_URL）+ .env 已配 CLOUDBASE_ENV_ID / CLOUDBASE_API_KEY。
"""
import argparse
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionLocal  # noqa: E402  直连读，与 DB_DRIVER 无关
from app.models import (AdminSession, AppSetting, Artifact, ContentDraft,  # noqa: E402
                        Entitlement, GenerationTask, InquiryCard, Lesson,
                        LlmUsage, PlaySession, QuotaCounter, Source,
                        UserIdentity)
from app.storage_cb import client  # noqa: E402  网关写，不读 settings.db_driver

client.set_timeout(60.0)  # SHARED 网关批量写入偶发慢响应，批量场景放宽超时
BATCH = 50

# 迁移顺序（父表在前）：表名 → (ORM 类, 主键列)
PLAN: list[tuple[str, type, str]] = [
    ("lessons", Lesson, "id"),
    ("user_identities", UserIdentity, "id"),
    ("app_settings", AppSetting, "key"),
    ("sources", Source, "id"),
    ("generation_tasks", GenerationTask, "id"),
    ("artifacts", Artifact, "id"),
    ("llm_usage", LlmUsage, "id"),
    ("inquiry_cards", InquiryCard, "id"),
    ("entitlements", Entitlement, "id"),
    ("content_drafts", ContentDraft, "id"),
    ("play_sessions", PlaySession, "id"),
    ("quota_counters", QuotaCounter, "key"),
]
SKIP = {"admin_sessions": "登录会话为本机临时凭据，不迁移（重新登录即可）"}
SERIAL_TABLES = ["sources", "generation_tasks", "artifacts", "llm_usage",
                 "content_drafts"]  # 序列列名均为 id（写完由 setval 迁移复位）
WIPE_SAFE = {"quota_counters"}  # 目标库允许无条件清空的表（试点探针）


def to_jsonable(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v


def dump_row(obj) -> dict:
    return {c.name: to_jsonable(getattr(obj, c.name))
            for c in obj.__table__.columns}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wipe", action="store_true",
                    help="目标业务表非空时仍强制执行（先逐表清空目标再写入）")
    args = ap.parse_args()

    # 1. 本地全量读出（一个连接拉完，避免迁移中途写漂移）
    data: dict[str, list[dict]] = {}
    with SessionLocal() as s:
        for table, model, _pk in PLAN:
            rows = [dump_row(r) for r in s.query(model).all()]
            data[table] = rows
    print("本地读出：", {t: len(r) for t, r in data.items()})

    # 2. 目标表预检（冲突检测）
    conflicts = []
    for table, _model, pk in PLAN:
        remote = client.select(table, columns=pk)
        if remote and table not in WIPE_SAFE:
            conflicts.append(f"{table}: {len(remote)} 行")
    if conflicts:
        if not args.wipe:
            print("\n❌ 目标表已有数据，拒绝覆盖（探针残留请用 --wipe）：", "; ".join(conflicts))
            return 1
        print("⚠️  --wipe：清空目标业务表", "; ".join(conflicts))
        for table, _model, pk in PLAN:
            if table in WIPE_SAFE or f"{table}:" in "; ".join(conflicts):
                client.delete(table, filters={pk: "not.is.null"})

    # quota_counters 无论是否 --wipe 都先清（历史试点探针无保留价值）
    client.delete("quota_counters", filters={"key": "not.is.null"})

    # 3. 按依赖序写入
    print("\n写入 CloudBase：")
    for table, _model, pk in PLAN:
        rows = data[table]
        for i in range(0, len(rows), BATCH):
            client.insert(table, rows[i:i + BATCH])
        print(f"  {table}: {len(rows)} 行 ✓")

    # 4. 对账：本地 ↔ 远端逐表计数 + 行键集合比对
    print("\n对账：")
    fails = []
    for table, _model, pk in PLAN:
        remote_keys = sorted(str(r[pk]) for r in client.select(table, columns=pk))
        local_keys = sorted(str(r[pk]) for r in rows) if (rows := data[table]) else []
        ok = len(remote_keys) == len(local_keys) and \
            [str(k) for k in remote_keys] == local_keys
        print(f"  {table}: 本地 {len(local_keys)} / 远端 {len(remote_keys)} "
              f"{'✓' if ok else '✗'}")
        if not ok:
            fails.append(table)
    if fails:
        print(f"\n❌ 对账失败：{', '.join(fails)}")
        return 1

    print("\n✅ 数据搬迁完成。SERIAL 序列复位请再执行 setval 迁移"
          f"（涉及表：{', '.join(SERIAL_TABLES)}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
