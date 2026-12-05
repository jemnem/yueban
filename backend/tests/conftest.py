"""测试基座：PG 测试库（xueban_test）+ 每用例全表清空。

数据库隔离：DATABASE_URL 必须在任何 app 模块 import 之前定死（config/db 在 import 时读）。
前置条件：docker compose up -d db（宿主 5432 可达；容器内建 xueban_test 库）。
"""
import os
import sys
import tempfile
from pathlib import Path

_TMP_DIR = tempfile.mkdtemp(prefix="zhidu-test-")  # 保留：部分测试写临时文件
_TEST_DB = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://xueban:xueban_dev_password@localhost:5432/xueban_test",
)
os.environ["DATABASE_URL"] = _TEST_DB
# 测试固定走 SQLAlchemy 轨（本地 PG 测试库）；CloudBase 驱动行为由 test_storage_cb.py
# 显式 monkeypatch settings.db_driver 验证——.env 切 DB_DRIVER=cloudbase 不影响本套件
os.environ["DB_DRIVER"] = "sqlalchemy"
# 测试用管理端账号（config 在 import 时读取，必须先于 app 模块 import 设置）
import hashlib  # noqa: E402

os.environ.setdefault("ADMIN_USERNAME", "admin")
os.environ.setdefault("ADMIN_PASSWORD_SALT", "0123456789abcdef")
os.environ.setdefault(
    "ADMIN_PASSWORD_HASH",
    hashlib.pbkdf2_hmac("sha256", b"testpass", bytes.fromhex("0123456789abcdef"), 100_000).hex(),
)
# 配置中心（任务 3）：测试用 Fernet key（真实环境从 .env 读）
from cryptography.fernet import Fernet  # noqa: E402

os.environ.setdefault("SETTINGS_SECRET", Fernet.generate_key().decode())

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import SessionLocal, init_db  # noqa: E402

init_db()

# 现有功能测试不关心登录墙：全局放行 require_admin（test_admin_auth.py 内单独测真实校验）
from app.api.deps import require_admin  # noqa: E402
from app.main import app  # noqa: E402

app.dependency_overrides[require_admin] = lambda: None

import pytest  # noqa: E402

from sqlalchemy import text  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_tables():
    """每用例前清空业务表（FK 级联由库保证；TRUNCATE 一次性重置自增）"""
    yield
    with SessionLocal() as s:
        s.execute(text(
            "TRUNCATE lessons, sources, generation_tasks, artifacts, llm_usage, "
            "quota_counters, inquiry_cards, admin_sessions, user_identities, "
            "entitlements, app_settings, play_sessions, user_profiles, "
            "ops_actions, ops_insights, ops_runs, ops_rules RESTART IDENTITY CASCADE"))
        s.commit()
