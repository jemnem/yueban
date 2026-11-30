"""CloudBase PG REST 试点验证（feature/cloudbase-pg）：P1 配置中心 + P2-B1 会话/配额。

覆盖：
- P1：REST select/insert/update/delete + Fernet 密钥加密落库 + 删除回落默认
- B1：会话签发/校验/撤销（REST）+ RPC 原子操作（nonce 占坑防重放、计数自增、幂等绑定）
探针 key 均 pilot_ 前缀或运行后立即清理（试用期环境）。

用法：cd backend && .venv/bin/python scripts/cloudbase_pilot.py
前置：.env 已配置 CLOUDBASE_ENV_ID / CLOUDBASE_API_KEY；
     CloudBase PG 已应用 cloudbase/migrations/（app_settings + B1 表 + RPC）
"""
import os
import sys
import secrets
from datetime import timedelta
from pathlib import Path

os.environ["DB_DRIVER"] = "cloudbase"  # 必须先于 app.config 导入
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # backend/ 入 sys.path

from app import config_store  # noqa: E402
from app.config import settings  # noqa: E402
from app.models import utcnow  # noqa: E402
from app.storage_cb import quota as cb_quota  # noqa: E402
from app.storage_cb import sessions as cb_sessions  # noqa: E402
from app.storage_cb import settings_store  # noqa: E402


def main() -> int:
    assert settings.db_driver == "cloudbase", "DB_DRIVER=cloudbase 覆盖未生效"
    assert settings.cloudbase_env_id and settings.cloudbase_api_key, "缺少 CLOUDBASE_* 配置"

    key = "llm_model"
    original = config_store.get_config(key)
    print(f"[1] 连接 OK，当前 llm_model = {original!r}")

    config_store.set_config(key, "pilot-probe-model")
    assert config_store.get_config(key) == "pilot-probe-model"
    print("[2] 写入+读回 OK（REST insert -> select）")

    config_store.set_config(key, "pilot-probe-model-v2")
    assert config_store.get_config(key) == "pilot-probe-model-v2"
    print("[3] 覆盖更新 OK（select -> update）")

    secret = "pilot-secret-do-not-use"
    config_store.set_config("llm_api_key", secret)
    raw = settings_store.get_setting("llm_api_key")
    assert raw and raw != secret and raw.startswith("gAAAA"), "密钥未加密落库"
    assert config_store.get_config("llm_api_key") == secret
    print("[4] 密钥类 Fernet 加密落库 + 解密读回 OK")

    config_store.set_config(key, None)
    config_store.set_config("llm_api_key", None)
    assert config_store.get_config(key) == original
    assert settings_store.get_setting("llm_api_key") is None
    print("[5] 删除回落默认 OK，探针已清理")

    settings_store.set_setting("pilot_probe", "cloudbase-pilot-ok")
    print("[6] 留下 pilot_probe 标记行供服务端二次核验（稍后清理）")

    # ---------- P2-B1：会话 + 配额 ----------
    token = secrets.token_hex(32)
    now = utcnow()
    cb_sessions.create_session(token=token, kind="admin", created_at=now,
                               expires_at=now + timedelta(days=7))
    assert cb_sessions.session_valid(token, "admin"), "刚签发的会话校验应通过"
    assert not cb_sessions.session_valid(token, "portal"), "kind 互斥校验失败"
    print("[7] 会话签发 + REST 校验 + kind 互斥 OK")

    cb_sessions.delete_session(token)
    assert not cb_sessions.session_valid(token, "admin"), "撤销后的会话应失效"
    print("[8] 会话撤销 OK")

    probe = f"pilot_{secrets.token_hex(4)}"
    assert cb_quota.claim_nonce(probe) is True, "首次占坑应成功"
    assert cb_quota.claim_nonce(probe) is False, "二次占坑应失败（防重放）"
    print("[9] nonce 占坑防重放 OK（RPC claim_nonce）")

    n1 = cb_quota.quota_increment(probe, 1)
    n2 = cb_quota.quota_increment(probe, 2)
    assert (n1, n2) == (2, 4), f"自增序列异常: {n1}, {n2}"
    print("[10] 计数原子自增 OK（RPC quota_increment）")

    cb_sessions.bind_identity(anon_uuid="p" * 32, zhihu_user_id="pilot-zhihu-1",
                              bound_at=utcnow())
    cb_sessions.bind_identity(anon_uuid="p" * 32, zhihu_user_id="pilot-zhihu-1",
                              bound_at=utcnow())
    print("[11] 幂等绑定 ×2 OK（RPC bind_identity，冲突跳过）")

    # 清理 B1 探针（quota 行 + 绑定行）
    from app.storage_cb import client as cb_client
    cb_client.delete("quota_counters", filters={"key": f"eq.{probe}"})
    cb_client.delete("user_identities", filters={"anon_uuid": "eq." + "p" * 32})
    print("[12] B1 探针已清理")
    return 0


if __name__ == "__main__":
    sys.exit(main())
