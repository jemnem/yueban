"""配置：全部经 .env 加载（含 AI/知乎/数据库配置）"""
import json

from pathlib import Path

from pydantic_settings import BaseSettings

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    # 数据库运行时连接串（Supabase 走 session pooler：5432，用户 postgres.[PROJECT-REF]）
    database_url: str = ""

    # 迁移专用直连串（Supabase Direct connection：5432，用户 postgres）。
    # Alembic 需要会话级能力（DDL / advisory lock / prepared statement），不能走 transaction pooler。
    # 留空则回退到 database_url（本地开发 / 独立 PG 无需配置）。
    database_url_migrate: str = ""

    @property
    def migrate_url(self) -> str:
        """Alembic 使用的连接串：优先 migrate 直连，缺省回退运行时串。"""
        return self.database_url_migrate or self.database_url

    # CloudBase PG（feature/cloudbase-pg，路线 A）：SHARED 实例无 TCP 直连，
    # 已迁移的存储走 HTTP 网关（PostgREST 兼容 REST）；未迁移部分仍走 DATABASE_URL。
    cloudbase_env_id: str = ""      # 如 yueban-history-xxxx（不含域名）
    cloudbase_api_key: str = ""     # service_role API Key：绕过 RLS，仅限后端，不入库不进前端
    db_driver: str = "sqlalchemy"   # sqlalchemy=默认全量直连 | cloudbase=已迁移表走 HTTP 网关

    @property
    def cloudbase_rdb_base_url(self) -> str:
        """CloudBase PG REST 网关基址（PostgREST 兼容，契约见 cloudbase/migrations/README.md）"""
        return f"https://{self.cloudbase_env_id}.api.tcloudbasegateway.com/v1/rdb/rest"

    # CORS：允许的前端来源，逗号分隔（默认管理端 5173 + 门户 5174 的 dev server）
    cors_origins: str = "http://localhost:5173,http://localhost:5174"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


    # LLM（OpenAI 兼容协议，全部来自 .env）
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    # per-agent 模型覆盖 JSON：LLM_MODELS_JSON='{"fact_check": "model-b"}'（键=agent 名）；留空 = 全部走 llm_model
    llm_models_json: str = ""

    @property
    def llm_models(self) -> dict[str, str]:
        return json.loads(self.llm_models_json) if self.llm_models_json.strip() else {}
    llm_thinking: str = "disabled"  # Ark: enabled/disabled/auto；其他协议端点留空忽略
    # LLM 超时（秒）：llm_timeout 用于 JSON 非流式调用；llm_stream_timeout 用于流式长文本生成
    llm_timeout: int = 60
    llm_stream_timeout: int = 180

    # 知乎开放平台
    zhihu_api_base_url: str = "https://developer.zhihu.com"
    zhihu_access_secret: str = ""
    zhihu_quota: int = 500

    # 知乎 OAuth（P1）：app_key/密钥类仅服务端；批准前留空 = 登录入口返回"OAuth 申请中"
    zhihu_oauth_app_id: str = ""
    zhihu_oauth_app_key: str = ""
    zhihu_oauth_redirect_uri: str = ""

    # 并发
    max_concurrent_generations: int = 3

    # 配置中心密钥（任务 3）：Fernet key，加密落库密钥类配置；为空则启动拒绝
    settings_secret: str = ""

    # 管理端登录墙：用户名+密码登录，服务端签发会话 token（AdminSession，7 天过期）
    admin_username: str = "admin"
    admin_password_salt: str = ""  # 随机 hex
    admin_password_hash: str = ""  # PBKDF2-HMAC-SHA256(password, bytes.fromhex(salt), 100000).hex()

    model_config = {"env_file": BASE_DIR / ".env", "extra": "ignore"}


settings = Settings()
