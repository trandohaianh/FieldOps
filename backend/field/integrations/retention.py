"""Dọn bản ghi tích hợp cũ (job retention hằng ngày gọi)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.orm import Session

from field.models import FieldIntegrationEvent, FieldWebhookDelivery


def purge_old_records(db: Session, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    events = db.execute(
        delete(FieldIntegrationEvent).where(FieldIntegrationEvent.received_at < now - timedelta(days=90))
    ).rowcount
    delivered = db.execute(
        delete(FieldWebhookDelivery).where(
            FieldWebhookDelivery.status == "delivered", FieldWebhookDelivery.created_at < now - timedelta(days=30)
        )
    ).rowcount
    dead = db.execute(
        delete(FieldWebhookDelivery).where(
            FieldWebhookDelivery.status == "dead", FieldWebhookDelivery.created_at < now - timedelta(days=90)
        )
    ).rowcount
    db.commit()
    return {"integration_events_deleted": events or 0, "webhook_deliveries_deleted": (delivered or 0) + (dead or 0)}
