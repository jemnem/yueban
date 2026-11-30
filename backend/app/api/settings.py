"""配置中心 API（任务 3）：GET 按组读配置（密钥掩码），PUT 单项写入（白名单/类型校验）"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..config import settings
from ..config_store import CONFIG_KEYS, INT_KEYS, SECRET_KEYS, get_config, set_config
from ..db import SessionLocal
from ..models import AppSetting

router = APIRouter()

# 分组展示（前端三组表单顺序与此一致）
_GROUPS: dict[str, tuple[str, ...]] = {
    "llm": ("llm_base_url", "llm_api_key", "llm_model", "llm_models_json",
            "llm_thinking", "llm_timeout", "llm_stream_timeout"),
    "zhihu": ("zhihu_api_base_url", "zhihu_access_secret", "zhihu_quota"),
    "oauth": ("zhihu_oauth_app_id", "zhihu_oauth_app_key", "zhihu_oauth_redirect_uri"),
    "run": ("max_concurrent_generations",),
}


class SettingBody(BaseModel):
    key: str
    value: str | int | None = None


@router.get("")
def list_settings():
    """按组返回 {key: {value, is_secret, env_override, db_override, masked, has_value}}；密钥永不回明文。
    env_override=True = .env 里该项非空，**环境变量优先于 DB 值**（运维覆盖通道，配置页填写暂不生效）。"""
    # db_override 标记：cloudbase 轨走 REST，sqlalchemy 轨走本地 PG（漏分发起 500）
    if settings.db_driver == "cloudbase":
        from ..storage_cb import settings_store as _ss

        overrides = _ss.list_keys()
    else:
        with SessionLocal() as s:
            overrides = {r.key for r in s.query(AppSetting.key)}
    groups: dict[str, dict] = {}
    for group, keys in _GROUPS.items():
        items: dict[str, dict] = {}
        for key in keys:
            is_secret = key in SECRET_KEYS
            val = get_config(key)
            env_override = key not in INT_KEYS and bool(getattr(settings, key, ""))
            if is_secret:
                # 密钥类永远掩码（env/DB 哪个生效都只显尾 4 位）；空值 = 未配置
                has = bool(val)
                items[key] = {
                    "value": f"****{str(val)[-4:]}" if has else "",
                    "is_secret": True, "db_override": key in overrides,
                    "env_override": env_override,
                    "masked": has, "has_value": has,
                }
            else:
                items[key] = {
                    "value": val, "is_secret": False, "db_override": key in overrides,
                    "env_override": env_override,
                    "masked": False, "has_value": True,
                }
        groups[group] = items
    return {"groups": groups}


@router.put("")
def update_setting(body: SettingBody):
    """单项写入：非法 key 400；密钥留空跳过；int 校验；null 删行回落 env"""
    if body.key not in CONFIG_KEYS:
        raise HTTPException(400, f"非法配置项：{body.key}")
    if body.value is None:
        set_config(body.key, None)
        return {"ok": True}
    if body.key in SECRET_KEYS:
        if str(body.value).strip() == "":
            return {"ok": True}  # 留空不修改（保持原值）
        set_config(body.key, str(body.value))
    elif body.key in INT_KEYS:
        try:
            set_config(body.key, int(body.value))
        except (TypeError, ValueError):
            raise HTTPException(400, f"{body.key} 必须是整数")
    else:
        set_config(body.key, str(body.value))
    return {"ok": True}


@router.post("/test/llm")
def test_llm():
    """大模型连通性测试：用生效配置发一次最小对话（max_tokens=1，成本可忽略）。"""
    import time as _t

    import httpx

    base = str(get_config("llm_base_url") or "").rstrip("/")
    key = str(get_config("llm_api_key") or "")
    model = str(get_config("llm_model") or "")
    if not (base and key and model):
        missing = [n for n, v in (("LLM_BASE_URL", base), ("LLM_API_KEY", key), ("LLM_MODEL", model)) if not v]
        return {"ok": False, "message": f"配置不完整：{'、'.join(missing)} 为空"}
    started = _t.time()
    try:
        resp = httpx.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1},
            timeout=15,
        )
        latency = int((_t.time() - started) * 1000)
        if resp.status_code >= 400:
            return {"ok": False, "latency_ms": latency,
                    "message": f"HTTP {resp.status_code}：{resp.text[:120]}"}
        return {"ok": True, "latency_ms": latency, "message": f"模型 {model} 连通正常"}
    except Exception as e:  # noqa: BLE001  网络层失败也要给出可读结论
        return {"ok": False, "latency_ms": int((_t.time() - started) * 1000),
                "message": f"连接失败：{type(e).__name__}"}


@router.post("/test/zhihu")
def test_zhihu():
    """知乎连通性测试：调一次 Count=1 的搜索（不消耗配额，绕过 _consume）。"""
    import time as _t

    import httpx
    from datetime import datetime, timezone

    base = str(get_config("zhihu_api_base_url") or "").rstrip("/")
    key = str(get_config("zhihu_access_secret") or "")
    if not (base and key):
        return {"ok": False, "message": "配置不完整：知乎 API 地址或 ACCESS_SECRET 为空"}
    started = _t.time()
    try:
        resp = httpx.get(
            f"{base}/api/v1/content/zhihu_search",
            params={"Query": "历史", "Count": 1},
            headers={"Authorization": f"Bearer {key}",
                     "X-Request-Timestamp": str(int(datetime.now(timezone.utc).timestamp()))},
            timeout=15,
        )
        latency = int((_t.time() - started) * 1000)
        if resp.status_code >= 400:
            return {"ok": False, "latency_ms": latency,
                    "message": f"HTTP {resp.status_code}：{resp.text[:120]}"}
        items = (resp.json().get("Data") or {}).get("Items") or []
        return {"ok": True, "latency_ms": latency,
                "message": "连通正常" + (f"（返回 {len(items)} 条样例）" if items else "")}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "latency_ms": int((_t.time() - started) * 1000),
                "message": f"连接失败：{type(e).__name__}"}
