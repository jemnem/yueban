"""额度计数持久化单测：DB 落库、原子递增、超限拒绝（替代进程内计数器）"""
import sys
from pathlib import Path

import pytest
from sqlalchemy import delete, select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import SessionLocal
from app.models import QuotaCounter
from app.config import settings
from app.tools import zhihu_client
from app.tools.zhihu_client import QuotaExceeded


def _clear() -> None:
    with SessionLocal() as s:
        s.execute(delete(QuotaCounter).where(QuotaCounter.key == "zhihu_search"))
        s.commit()


def test_consume_accumulates(monkeypatch):
    _clear()
    monkeypatch.setattr(settings, "zhihu_quota", 10)
    zhihu_client._consume()
    zhihu_client._consume()
    assert zhihu_client.quota_left() == 8


def test_quota_exhausted_blocks_search(monkeypatch):
    _clear()
    monkeypatch.setattr(settings, "zhihu_quota", 2)
    zhihu_client._consume(2)
    assert zhihu_client.quota_left() == 0
    # search 的额度检查在 httpx 调用之前，不会真发网络请求
    with pytest.raises(QuotaExceeded):
        zhihu_client.search("测试")


def test_persisted_in_db(monkeypatch):
    _clear()
    monkeypatch.setattr(settings, "zhihu_quota", 10)
    zhihu_client._consume()
    zhihu_client._consume()
    zhihu_client._consume(3)
    # 新会话读库，模拟重启后重新查询
    with SessionLocal() as s:
        row = s.execute(
            select(QuotaCounter).where(QuotaCounter.key == "zhihu_search")
        ).scalar_one()
        assert row.count == 5
