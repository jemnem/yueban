"""quota_counters 的 CloudBase PG REST 实现（P2-B1）：原子操作全部走 RPC。

对应 SQLAlchemy 路径：api/nonces.py（占坑防重放）、api/play.py + tools/zhihu_client.py
（计数自增，B3/B4 接入）。PostgREST 无跨语句事务，check-then-set 一律禁止，
占坑/自增由数据库函数 claim_nonce / quota_increment 单语句保证原子性。
"""
from . import client


def claim_nonce(key: str) -> bool:
    """nonce 一次性占坑：True=首次占用（放行），False=已存在（重放拒绝）。"""
    return bool(client.rpc("claim_nonce", {"p_key": key}))


def quota_increment(key: str, n: int = 1) -> int:
    """计数原子自增并返回最新值（首次插入即初值 n）。"""
    return int(client.rpc("quota_increment", {"p_key": key, "p_n": n}))
