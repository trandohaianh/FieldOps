"""Giới hạn tần suất cho các endpoint xác thực (chống dò mật khẩu, spam đăng ký/email).

Bộ đếm cửa sổ trượt. Có REDIS_URL thì đếm trong Redis (sorted set, mọi worker/instance dùng
chung — nhiều worker uvicorn mà đếm trong RAM thì giới hạn thực tế nhân lên theo số worker).
Không có REDIS_URL (dev/test) hoặc Redis tạm lỗi: đếm trong RAM của process.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import deque

from fastapi import HTTPException, Request

from config import AUTH_RATE_LIMIT_ENABLED, TRUSTED_PROXY_HOPS

# (số lần, cửa sổ giây)
LIMITS: dict[str, tuple[int, int]] = {
    # Sai mật khẩu đếm theo cặp (IP, email): đếm chỉ theo email thì người lạ gõ sai 10 lần là
    # khoá được tài khoản của bất kỳ ai. Trần theo riêng email cao hơn nhiều, chặn dò phân tán.
    "login:ip_email": (10, 15 * 60),
    "login:email": (50, 15 * 60),
    "login:ip": (30, 15 * 60),
    "register:ip": (10, 60 * 60),
    "google:ip": (30, 15 * 60),
    "email:address": (5, 60 * 60),
    "email:ip": (20, 60 * 60),
    # Xoá tài khoản cần nhập lại mật khẩu: chặn dò mật khẩu bằng token đã bị lộ.
    "delete:user": (5, 60 * 60),
    # Hỏi đáp RAG: câu lấy từ cache/tài liệu không tốn hạn mức ngày nên cần trần tần suất riêng
    # (mỗi lượt cache trượt vẫn tốn một lần embedding câu hỏi). Widget: theo (token, IP) khách.
    "ask:user": (30, 60),
    "ask:embed": (20, 60),
}

logger = logging.getLogger(__name__)
_REDIS_PREFIX = "fieldops:ratelimit:"

_lock = threading.Lock()
_hits: dict[tuple[str, str], deque[float]] = {}


def client_ip(request: Request | None) -> str:
    """IP của người dùng để đếm giới hạn.

    Mặc định dùng client.host: uvicorn chạy với --proxy-headers + --forwarded-allow-ips=<IP proxy>
    (Caddy/nginx) thì đó đã là IP thật. Trên Render/Railway, peer luôn là proxy của nền tảng nên
    mọi người dùng chung một IP — 30 lần đăng nhập sai ở bất kỳ đâu khoá đăng nhập của tất cả.
    Đặt TRUSTED_PROXY_HOPS=N (số proxy tin cậy phía trước API) để lấy phần tử thứ N TÍNH TỪ
    PHẢI của X-Forwarded-For: các proxy tin cậy tự nối thêm vào bên phải, nên client không giả
    được phần đó (giả ở bên trái thì bị bỏ qua). Không lấy phần tử trái nhất như --forwarded-allow-ips=*.
    """
    if request is None:
        return "unknown"
    hops = TRUSTED_PROXY_HOPS
    if hops > 0:
        chain = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
        if len(chain) >= hops:
            return chain[-hops]
    if request.client is None:
        return "unknown"
    return request.client.host or "unknown"


def _shared_client():
    """Client Redis dùng chung (cùng pool với cache RAG) hoặc None khi không cấu hình/không kết nối được."""
    try:
        from rag.cache import _redis

        return _redis()
    except Exception:
        return None


def _redis_window(client, bucket: str, limit: int, window: float) -> float | None:
    """Cửa sổ trượt trong Redis: thêm rồi đếm trong một MULTI. Trả None nếu được phép,
    hoặc số giây cần chờ. Lượt vượt ngưỡng bị gỡ lại nên không chiếm chỗ của lượt sau."""
    now = time.time()
    member = f"{now:.6f}:{uuid.uuid4().hex[:12]}"
    pipe = client.pipeline(transaction=True)
    pipe.zremrangebyscore(bucket, "-inf", now - window)
    pipe.zadd(bucket, {member: now})
    pipe.zcard(bucket)
    pipe.zrange(bucket, 0, 0, withscores=True)
    pipe.pexpire(bucket, int(window * 1000) + 1000)
    _, _, count, oldest, _ = pipe.execute()
    if count <= limit:
        return None
    client.zrem(bucket, member)
    oldest_at = float(oldest[0][1]) if oldest else now
    return oldest_at + window - now


def _memory_window(bucket_key: tuple[str, str], limit: int, window: float) -> float | None:
    now = time.monotonic()
    with _lock:
        bucket = _hits.setdefault(bucket_key, deque())
        while bucket and bucket[0] <= now - window:
            bucket.popleft()
        if len(bucket) >= limit:
            return bucket[0] + window - now
        bucket.append(now)
        if len(_hits) > 50_000:  # tránh phình bộ nhớ khi bị quét
            for stale in [k for k, v in _hits.items() if not v or v[-1] <= now - 3600]:
                _hits.pop(stale, None)
    return None


def window_hit(scope: str, key: str, limit: int, window: float) -> float | None:
    """Đếm 1 lần cho (scope, key). Trả None nếu còn trong giới hạn, ngược lại số giây cần chờ."""
    key = key.lower()
    client = _shared_client()
    if client is not None:
        try:
            return _redis_window(client, f"{_REDIS_PREFIX}{scope}:{key}", limit, window)
        except Exception:
            # Redis chập chờn: vẫn giới hạn (theo process) thay vì bỏ hẳn hoặc trả 500.
            logger.warning("Rate limit: Redis unavailable, falling back to in-process counter", exc_info=True)
    return _memory_window((scope, key), limit, window)


def hit(scope: str, key: str) -> None:
    """Đếm 1 lần; raise 429 nếu vượt giới hạn."""
    if not AUTH_RATE_LIMIT_ENABLED or not key:
        return
    limit, window = LIMITS[scope]
    retry = window_hit(scope, key, limit, window)
    if retry is not None:
        _record("rate_limited", scope)
        raise HTTPException(
            status_code=429,
            detail="Bạn thao tác quá nhanh. Vui lòng thử lại sau ít phút.",
            headers={"Retry-After": str(max(1, int(retry) + 1))},
        )


def reset(scope: str | None = None, key: str | None = None) -> None:
    with _lock:
        if scope is None:
            _hits.clear()
        else:
            _hits.pop((scope, (key or "").lower()), None)
    if scope is None:
        return  # chỉ test gọi reset toàn bộ; không quét/xoá khoá trên Redis dùng chung
    client = _shared_client()
    if client is not None:
        try:
            client.delete(f"{_REDIS_PREFIX}{scope}:{(key or '').lower()}")
        except Exception:
            logger.warning("Rate limit: could not reset Redis bucket", exc_info=True)


def _record(event: str, result: str) -> None:
    try:
        from metrics import AUTH_EVENTS

        AUTH_EVENTS.labels(event=event, result=result).inc()
    except Exception:
        pass
