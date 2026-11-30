"""完局 nonce（P0-1 修复）：play_data 签发无状态 nonce，完局上报必须携带并通过校验才算 verified。

威胁模型：POST /api/stats/session 完全公开（sendBeacon 无法读响应，无法走"开局发 session_id"），
任何字段都是客户端可控。本机制把伪造完局的成本从"一次 curl"提高到
"先 GET play_data 拿合法 nonce + 等待服务端最短时长 + 伪造决策序列"——
挡住脚本小子的随手伪造；有耐心的定向攻击者仍可绕过，彻底防护需服务端权威对局状态（V0.2）。
"""
import hashlib
import hmac
import json
import time

from ..config import settings

# 服务端时钟测量的最短游玩时长：低于此的 nonce 一律不算完局（真实玩家不可能 30s 内完局）
MIN_PLAY_SECONDS = 30
# nonce 最大有效期：跨天回放窗口封顶
NONCE_TTL_SECONDS = 86400


def sign_nonce(lesson_id: str, user_key: str, ts: int | None = None) -> str:
    """b64(payload).sig，与 oauth state 同模式：无状态、多 worker 一致"""
    payload = {"l": lesson_id, "u": user_key, "ts": ts if ts is not None else int(time.time())}
    raw = json.dumps(payload, separators=(",", ":")).encode()
    body = raw.hex()  # payload 短，直接 hex，省 base64 编解码
    sig = hmac.new(settings.settings_secret.encode(), body.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{body}.{sig}"


def verify_nonce(nonce: str, lesson_id: str, user_key: str, now: float | None = None) -> bool:
    """签名 + 归属 + 服务端时钟窗校验（下限 = MIN_PLAY_SECONDS，上限 = TTL）"""
    try:
        body, sig = nonce.rsplit(".", 1)
        expect = hmac.new(settings.settings_secret.encode(), body.encode(), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(sig, expect):
            return False
        p = json.loads(bytes.fromhex(body).decode())
        if p.get("l") != lesson_id or p.get("u") != user_key:
            return False
        age = (now if now is not None else time.time()) - int(p.get("ts", 0))
        return MIN_PLAY_SECONDS <= age <= NONCE_TTL_SECONDS
    except Exception:  # noqa: BLE001 任何畸形 nonce 一律 False
        return False


def verify_nonce_once(nonce: str, lesson_id: str, user_key: str) -> bool:
    """verify_nonce + **一次性消费**（防重放，postgres-storage/P1）：
    合法 nonce 用 QuotaCounter 原子占坑（key=nonce 体摘要），占坑失败 = 已被用过的重放，拒绝。"""
    if not verify_nonce(nonce, lesson_id, user_key):
        return False
    body = nonce.rsplit(".", 1)[0]
    key = f"nonce:{hashlib.sha256(body.encode()).hexdigest()[:32]}"
    if settings.db_driver == "cloudbase":
        from ..storage_cb import quota as cb_quota
        return cb_quota.claim_nonce(key)  # RPC：单语句占坑，无 check-then-set 竞态
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from ..db import SessionLocal
    from ..models import QuotaCounter
    with SessionLocal() as s:
        claimed = s.execute(
            pg_insert(QuotaCounter)
            .values(key=key, count=1)
            .on_conflict_do_nothing(index_elements=["key"])
            .returning(QuotaCounter.key))  # psycopg3 INSERT rowcount 恒 -1，冲突判定必须 RETURNING
        s.commit()
        return claimed.first() is not None
