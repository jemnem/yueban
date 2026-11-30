"""CloudBase PG REST 试点验证（feature/cloudbase-pg P1）：配置中心全链路。

覆盖：REST select/insert/update/delete + Fernet 密钥加密落库 + 删除回落默认。
探针 key=llm_model / llm_api_key（试用期环境，结束时全部清理）。

用法：cd backend && DB_DRIVER=cloudbase .venv/bin/python scripts/cloudbase_pilot.py
前置：.env 已配置 CLOUDBASE_ENV_ID / CLOUDBASE_API_KEY；
     CloudBase PG 已应用 cloudbase/migrations/*_create_app_settings.sql
"""
import os
import sys
from pathlib import Path

os.environ["DB_DRIVER"] = "cloudbase"  # 必须先于 app.config 导入
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # backend/ 入 sys.path

from app import config_store  # noqa: E402
from app.config import settings  # noqa: E402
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
