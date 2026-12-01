"""Rate-limit dùng chung qua Redis khi có REDIS_URL; RAM theo process khi không có (dev/test).

Không có fakeredis trong requirements nên dùng một fake tối giản cho đúng các lệnh sorted-set
mà bộ đếm cửa sổ trượt dùng. Hai "worker" = hai lần gọi độc lập cùng trỏ vào một Redis.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from auth import ratelimit


class _FakePipeline:
    def __init__(self, redis: FakeRedis):
        self._redis, self._ops = redis, []

    def __getattr__(self, name):
        def queue(*args, **kwargs):
            self._ops.append((name, args, kwargs))
            return self

        return queue

    def execute(self):
        return [getattr(self._redis, name)(*args, **kwargs) for name, args, kwargs in self._ops]


class FakeRedis:
    def __init__(self):
        self.zsets: dict[str, dict[str, float]] = {}
        self.ttl_ms: dict[str, int] = {}
        self.fail = False

    def _check(self):
        if self.fail:
            raise ConnectionError("redis down")

    def pipeline(self, transaction=True):
        self._check()
        return _FakePipeline(self)

    def zremrangebyscore(self, key, lo, hi):
        z = self.zsets.get(key, {})
        lo = float("-inf") if lo == "-inf" else float(lo)
        gone = [m for m, s in z.items() if lo <= s <= float(hi)]
        for m in gone:
            del z[m]
        return len(gone)

    def zadd(self, key, mapping):
        self.zsets.setdefault(key, {}).update(mapping)
        return len(mapping)

    def zcard(self, key):
        return len(self.zsets.get(key, {}))

    def zrange(self, key, start, end, withscores=False):
        items = sorted(self.zsets.get(key, {}).items(), key=lambda kv: kv[1])[start : end + 1]
        return items if withscores else [m for m, _ in items]

    def pexpire(self, key, ms):
        self.ttl_ms[key] = ms
        return True

    def zrem(self, key, member):
        self._check()
        return 1 if self.zsets.get(key, {}).pop(member, None) is not None else 0

    def delete(self, *keys):
        self._check()
        return sum(1 for k in keys if self.zsets.pop(k, None) is not None)


@pytest.fixture
def shared(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(ratelimit, "AUTH_RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(ratelimit, "_shared_client", lambda: fake)
    monkeypatch.setitem(ratelimit.LIMITS, "test:scope", (3, 60))
    return fake


def test_limit_is_shared_across_workers_via_redis(shared):
    for _ in range(3):
        ratelimit.hit("test:scope", "User@Example.com")
    # Bộ nhớ RAM của process này trống: số đếm nằm ở Redis, worker khác cũng thấy.
    ratelimit._hits.clear()
    with pytest.raises(HTTPException) as exc:
        ratelimit.hit("test:scope", "user@example.com")
    assert exc.value.status_code == 429
    assert 1 <= int(exc.value.headers["Retry-After"]) <= 61
    key = "fieldops:ratelimit:test:scope:user@example.com"
    assert len(shared.zsets[key]) == 3  # lượt bị từ chối không chiếm chỗ
    assert shared.ttl_ms[key] >= 60_000  # khoá tự hết hạn, Redis không phình


def test_reset_clears_redis_bucket(shared):
    for _ in range(3):
        ratelimit.hit("test:scope", "a")
    ratelimit.reset("test:scope", "a")
    ratelimit.hit("test:scope", "a")  # không 429


def test_falls_back_to_memory_when_redis_unavailable(shared):
    shared.fail = True
    for _ in range(3):
        ratelimit.hit("test:scope", "b")
    with pytest.raises(HTTPException):
        ratelimit.hit("test:scope", "b")


def test_memory_mode_without_redis(monkeypatch):
    monkeypatch.setattr(ratelimit, "AUTH_RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(ratelimit, "_shared_client", lambda: None)
    monkeypatch.setitem(ratelimit.LIMITS, "test:scope", (2, 60))
    ratelimit.hit("test:scope", "c")
    ratelimit.hit("test:scope", "c")
    with pytest.raises(HTTPException):
        ratelimit.hit("test:scope", "c")


def test_shared_client_is_none_without_redis_url(monkeypatch):
    from rag import cache

    monkeypatch.setattr(cache, "REDIS_URL", "")
    assert ratelimit._shared_client() is None


def test_integration_inbound_rate_uses_shared_counter(shared):
    from field import integrations

    assert all(integrations._rate_ok(7, limit=2) for _ in range(2))
    ratelimit._hits.clear()
    assert not integrations._rate_ok(7, limit=2)
    assert integrations._rate_ok(8, limit=2)  # tích hợp khác có bộ đếm riêng
