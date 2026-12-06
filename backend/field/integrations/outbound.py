"""Chiều RA: outbox báo ngược CRM/NMS (field_webhook_deliveries), bộ gửi có thử lại và kick()."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from field.integrations import security
from field.models import FieldIntegration, FieldWebhookDelivery, ServiceCase

# Giữ tên logger của module cũ (field/integrations.py): log pipeline in %(name)s.
logger = logging.getLogger("field.integrations")

MAX_ATTEMPTS = 8
CLAIM_LEASE = timedelta(minutes=5)
# Hạn chót cho CẢ một lần gửi (kết nối + gửi + đọc phản hồi). Timeout của httpx tính theo từng lần
# đọc, nên một receiver "nhỏ giọt" 1 byte/9 s giữ dispatcher mãi, quá CLAIM_LEASE thì bị gửi trùng.
WEBHOOK_DEADLINE_SECONDS = float(os.getenv("FIELD_WEBHOOK_DEADLINE_SECONDS", "20"))
MAX_RESPONSE_BYTES = 4096


def enqueue_case_event(db: Session, case: ServiceCase, event_type: str, extra: dict | None = None) -> int:
    """Gọi TRƯỚC commit (cùng transaction với thay đổi ca) -> outbox không bao giờ lệch dữ liệu."""
    if not case.external_source or ":" not in case.external_source:
        return 0
    try:
        integration_id = int(case.external_source.split(":", 1)[1])
    except ValueError:
        return 0
    integration = db.get(FieldIntegration, integration_id)
    if not integration or not integration.is_active or not integration.outbound_url:
        return 0
    payload = {
        "event_id": uuid.uuid4().hex,
        "type": event_type,
        "occurred_at": datetime.now(UTC).isoformat(),
        "case": {
            "id": case.id,
            "external_ref": case.external_ref,
            "status": case.status,
            "assigned_to": case.assigned_to,
            "title": case.title,
            "scheduled_start": case.scheduled_start.isoformat() if case.scheduled_start else None,
        },
        **(extra or {}),
    }
    db.add(
        FieldWebhookDelivery(
            integration_id=integration.id,
            event_type=event_type,
            payload_json=json.dumps(payload, ensure_ascii=False),
            next_attempt_at=datetime.now(UTC),
        )
    )
    return 1


def _backoff(attempts: int) -> timedelta:
    """Chờ trước lần thử thứ attempts+1: 30 s, 60 s, 120 s… (±20% jitter để các delivery hỏng
    cùng lúc không dội lại đối tác cùng một giây). Trần 6 giờ cho MỘT lần chờ không bao giờ chạm
    tới với MAX_ATTEMPTS=8: lần chờ dài nhất là 32 phút, tổng 7 lần chờ ~63,5 phút."""
    import random

    base = min(30 * 2 ** max(attempts - 1, 0), 6 * 3600)
    return timedelta(seconds=base * random.uniform(0.8, 1.2))


def _permanent_failure(status_code: int | None) -> bool:
    """4xx là lỗi của chính yêu cầu (URL sai, bị từ chối): gửi lại y hệt 8 lần không thay đổi gì.
    408 (timeout) và 429 (quá tải) là tạm thời nên vẫn thử lại."""
    return status_code is not None and 400 <= status_code < 500 and status_code not in (408, 429)


class _DeadlineClient:
    """Client mặc định: mỗi POST chạy trong asyncio với hạn chót tổng và đọc giới hạn phản hồi.

    Huỷ (cancel) trong asyncio cắt được cả lúc đang chờ header lẫn body, điều mà timeout theo
    từng lần đọc của client đồng bộ không làm được.
    """

    def post(self, url, content, headers, extensions=None):
        import asyncio

        return asyncio.run(
            asyncio.wait_for(self._post(url, content, headers, extensions or {}), WEBHOOK_DEADLINE_SECONDS)
        )

    @staticmethod
    async def _post(url, content, headers, extensions):
        from types import SimpleNamespace

        import httpx

        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            async with client.stream("POST", url, content=content, headers=headers, extensions=extensions) as response:
                received = 0
                async for chunk in response.aiter_raw():
                    received += len(chunk)
                    if received >= MAX_RESPONSE_BYTES:
                        break
                return SimpleNamespace(status_code=response.status_code)

    def close(self) -> None:
        """Mỗi POST tự mở/đóng AsyncClient của nó; không có gì để đóng."""


def dispatch_due(db: Session, *, now: datetime | None = None, client=None, limit: int = 50) -> dict:
    from metrics import FIELD_WEBHOOKS

    now = now or datetime.now(UTC)
    rows = db.scalars(
        select(FieldWebhookDelivery)
        .where(FieldWebhookDelivery.status == "pending", FieldWebhookDelivery.next_attempt_at <= now)
        .order_by(FieldWebhookDelivery.id)
        .limit(limit)
    ).all()
    summary = defaultdict(int)
    own_client = client is None
    client = client or _DeadlineClient()
    try:
        for delivery in rows:
            # Container pipeline và kick() trong API (hoặc nhiều worker) cùng quét hàng đợi.
            # Giành quyền gửi bằng một UPDATE có điều kiện: chỉ một bên thấy rowcount == 1.
            # Nếu tiến trình chết giữa chừng, delivery tự đến hạn lại sau CLAIM_LEASE.
            claimed = db.execute(
                update(FieldWebhookDelivery)
                .where(
                    FieldWebhookDelivery.id == delivery.id,
                    FieldWebhookDelivery.status == "pending",
                    FieldWebhookDelivery.next_attempt_at <= now,
                )
                .values(next_attempt_at=now + CLAIM_LEASE)
                .execution_options(synchronize_session=False)
            ).rowcount
            db.commit()
            if claimed != 1:
                summary["skipped"] += 1
                continue
            db.refresh(delivery)
            integration = db.get(FieldIntegration, delivery.integration_id)
            if not integration or not integration.is_active or not integration.outbound_url:
                delivery.status, delivery.last_error = "dead", "kết nối đã tắt hoặc không còn URL"
                summary["dead"] += 1
                FIELD_WEBHOOKS.labels("outbound", "dead").inc()
                continue
            body = delivery.payload_json.encode()
            timestamp = str(int(time.time()))
            delivery.attempts += 1
            try:
                ips = security.validate_outbound_url(integration.outbound_url)
                response = security._post_pinned(
                    client,
                    integration.outbound_url,
                    ips,
                    content=body,
                    headers={
                        "Content-Type": "application/json",
                        "X-FieldOps-Timestamp": timestamp,
                        "X-FieldOps-Signature": security.sign(integration.secret, timestamp, body),
                        "X-FieldOps-Event": delivery.event_type,
                    },
                )
                delivery.response_code = response.status_code
                ok = 200 <= response.status_code < 300
                error = None if ok else f"HTTP {response.status_code}"
            except Exception as exc:  # mạng / DNS / SSRF bị chặn
                ok, error = False, f"{type(exc).__name__}: {str(exc)[:200]}"
            if ok:
                delivery.status, delivery.delivered_at, delivery.last_error = "delivered", now, None
                summary["delivered"] += 1
                FIELD_WEBHOOKS.labels("outbound", "delivered").inc()
            elif delivery.attempts >= MAX_ATTEMPTS or _permanent_failure(
                delivery.response_code if error and error.startswith("HTTP ") else None
            ):
                delivery.status, delivery.last_error = "dead", error
                summary["dead"] += 1
                FIELD_WEBHOOKS.labels("outbound", "dead").inc()
            else:
                delivery.next_attempt_at, delivery.last_error = now + _backoff(delivery.attempts), error
                summary["retry"] += 1
                FIELD_WEBHOOKS.labels("outbound", "retry").inc()
        db.commit()
    finally:
        if own_client:
            client.close()
    return dict(summary)


_kick_lock = threading.Lock()


def kick() -> None:
    """Gửi ngay (luồng nền) thay vì đợi worker pipeline quét 30 giây/lần."""
    if os.getenv("FIELD_WEBHOOK_INLINE", "1").lower() in ("0", "false", "no"):
        return
    if not _kick_lock.acquire(blocking=False):
        return

    def run():
        try:
            from database import SessionLocal

            with SessionLocal() as db:
                dispatch_due(db)
        except Exception:
            logger.exception("inline webhook dispatch failed")
        finally:
            _kick_lock.release()

    threading.Thread(target=run, name="webhook-kick", daemon=True).start()
