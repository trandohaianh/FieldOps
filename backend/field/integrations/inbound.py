"""Chiều VÀO: nhận sự kiện ticket CRM / cảnh báo NMS đã ký HMAC và áp vào ca hiện trường."""

from __future__ import annotations

import hmac
import json
import logging
import time
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database import get_db
from field.integrations import security
from field.models import FieldIntegration, FieldIntegrationEvent, ServiceCase, ServiceCaseEvent

# Giữ tên logger của module cũ (field/integrations.py): log pipeline in %(name)s.
logger = logging.getLogger("field.integrations")
public_router = APIRouter(prefix="/public/field", tags=["field integrations (public)"])

MAX_SKEW_SECONDS = 300
MAX_INBOUND_BYTES = 256 * 1024
EVENT_TYPES = {"ticket.created", "ticket.updated", "ticket.closed", "alarm.raised", "alarm.cleared"}
SEVERITY = {
    "critical": "urgent",
    "major": "high",
    "minor": "normal",
    "warning": "low",
    "info": "low",
    "urgent": "urgent",
    "high": "high",
    "normal": "normal",
    "low": "low",
}


def _parse_time(value) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone(UTC)


def _rate_ok(integration_id: int, limit: int = 120, window: float = 60.0) -> bool:
    # Dùng chung bộ đếm với auth: Redis khi có REDIS_URL (mọi worker), RAM khi dev.
    from auth.ratelimit import window_hit

    return window_hit("integration:inbound", str(integration_id), limit, window) is None


def _apply_fields(case: ServiceCase, data: dict) -> list[str]:
    changed = []
    mapping = {
        "title": ("title", 255),
        "description": ("symptom", 5000),
        "customer": ("customer_label", 160),
        "address": ("address", 500),
        "device_model": ("device_model", 160),
        "serial_number": ("serial_number", 160),
    }
    for key, (attr, size) in mapping.items():
        if data.get(key) not in (None, "") and str(data[key])[:size] != getattr(case, attr):
            setattr(case, attr, str(data[key])[:size])
            changed.append(attr)
    lat, lng = data.get("latitude"), data.get("longitude")
    if (
        isinstance(lat, (int, float))
        and isinstance(lng, (int, float))
        and -90 <= lat <= 90
        and -180 <= lng <= 180
        and (case.latitude, case.longitude) != (float(lat), float(lng))
    ):
        case.latitude, case.longitude = float(lat), float(lng)
        changed.append("location")
    level = SEVERITY.get(str(data.get("priority") or data.get("severity") or "").lower())
    if level and level != case.priority:
        case.priority = level
        changed.append("priority")
    for key in ("window_start", "window_end"):
        moment = _parse_time(data.get(key))
        if moment and moment != _as_utc(getattr(case, key)):
            setattr(case, key, moment)
            changed.append(key)
    return changed


def _as_utc(value: datetime | None) -> datetime | None:
    """SQLite trả datetime không múi giờ (đã lưu UTC); so sánh với datetime có múi giờ cần chuẩn hoá."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


@public_router.post("/integrations/{public_id}/events")
async def inbound_event(public_id: str, request: Request, db: Session = Depends(get_db)):
    from metrics import FIELD_WEBHOOKS

    integration = db.scalar(select(FieldIntegration).where(FieldIntegration.public_id == public_id))
    if not integration or not integration.is_active:
        FIELD_WEBHOOKS.labels("inbound", "rejected").inc()
        raise HTTPException(status_code=404, detail="Unknown integration")
    # Endpoint công khai (chỉ cần public_id): không đọc cả body vào RAM rồi mới kiểm kích thước.
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_INBOUND_BYTES:
        raise HTTPException(status_code=413, detail="Payload too large")
    buffer = bytearray()
    async for chunk in request.stream():
        buffer += chunk
        if len(buffer) > MAX_INBOUND_BYTES:
            raise HTTPException(status_code=413, detail="Payload too large")
    raw = bytes(buffer)
    timestamp = request.headers.get("x-fieldops-timestamp", "")
    signature = request.headers.get("x-fieldops-signature", "")
    try:
        skew = abs(time.time() - int(timestamp))
    except ValueError:
        skew = MAX_SKEW_SECONDS + 1
    if skew > MAX_SKEW_SECONDS or not hmac.compare_digest(signature, security.sign(integration.secret, timestamp, raw)):
        FIELD_WEBHOOKS.labels("inbound", "rejected").inc()
        raise HTTPException(status_code=401, detail="Invalid signature or timestamp")
    if not _rate_ok(integration.id):
        raise HTTPException(status_code=429, detail="Too many events")
    try:
        payload = json.loads(raw)
        event_id, event_type = str(payload["event_id"])[:128], str(payload["type"])
        external_ref, data = str(payload["external_ref"])[:128], payload.get("data") or {}
    except (ValueError, KeyError, TypeError):
        raise HTTPException(status_code=422, detail="Body must have event_id, type, external_ref, data") from None
    if event_type not in EVENT_TYPES or not isinstance(data, dict) or not event_id or not external_ref:
        raise HTTPException(status_code=422, detail=f"type must be one of {sorted(EVENT_TYPES)}")

    seen = db.scalar(
        select(FieldIntegrationEvent).where(
            FieldIntegrationEvent.integration_id == integration.id, FieldIntegrationEvent.event_id == event_id
        )
    )
    if seen:
        FIELD_WEBHOOKS.labels("inbound", "duplicate").inc()
        return {"duplicate": True, "case_id": seen.case_id, "outcome": seen.outcome}

    source = f"{integration.kind}:{integration.id}"
    case = db.scalar(
        select(ServiceCase).where(
            ServiceCase.workspace_id == integration.workspace_id,
            ServiceCase.external_source == source,
            ServiceCase.external_ref == external_ref,
        )
    )
    actor = integration.created_by
    outcome = "ignored"
    address_changed = False
    pushed = 0
    source_updated_at = _parse_time(payload.get("updated_at") or data.get("updated_at"))
    applied_at = _as_utc(case.external_updated_at) if case is not None else None
    if source_updated_at is not None and applied_at is not None and source_updated_at < applied_at:
        # F5-A: sự kiện đến trễ (CRM gửi lại, hàng đợi đảo thứ tự) — bản đang có mới hơn, bỏ qua.
        logger.info(
            "integration %s: stale event %s for %s ignored (%s < %s)",
            integration.id,
            event_id,
            external_ref,
            source_updated_at.isoformat(),
            applied_at.isoformat(),
        )
        outcome = "stale_ignored"
    elif case is None and event_type in ("ticket.created", "alarm.raised", "ticket.updated"):
        title = str(data.get("title") or "").strip()
        symptom = str(data.get("description") or "").strip()
        if len(title) < 3 or len(symptom) < 3:
            raise HTTPException(status_code=422, detail="data.title and data.description are required to open a case")
        case = ServiceCase(
            workspace_id=integration.workspace_id,
            created_by=actor,
            assigned_to=integration.default_assignee,
            title=title[:255],
            symptom=symptom[:5000],
            external_source=source,
            external_ref=external_ref,
        )
        address_changed = "address" in _apply_fields(case, data)
        db.add(case)
        try:
            db.flush()
        except IntegrityError:
            # Hai sự kiện khác event_id cho cùng external_ref mới đến song song và bản kia đã
            # tạo ca trước (ix_field_case_external). Sự kiện này chưa được ghi nhận nên an toàn
            # khi CRM gửi lại: lần sau sẽ đi nhánh cập nhật ca. Trả 503 có thể thử lại, không 500.
            db.rollback()
            raise HTTPException(
                status_code=503, detail="Concurrent event for this external_ref; retry", headers={"Retry-After": "1"}
            ) from None
        if case.assigned_to is not None:
            # M15: ca CRM tự giao cho người mặc định -> báo người đó (không có người giao nên actor=None).
            from field import push

            pushed += push.enqueue(db, case.assigned_to, case.id, "assigned", actor_id=None)
        label = "ticket CRM" if integration.kind == "crm" else "cảnh báo NMS"
        db.add(
            ServiceCaseEvent(
                case_id=case.id,
                actor_id=actor,
                event_type="created",
                detail=f"Tạo từ {label} {external_ref} ({integration.name})",
            )
        )
        outcome = "created"
    elif case is not None and event_type in ("ticket.created", "alarm.raised", "ticket.updated"):
        changed = _apply_fields(case, data)
        if "address" in changed:
            address_changed = True
            case.location_suggestion_json = None  # gợi ý vị trí (M13) thuộc địa chỉ cũ
        if changed:
            db.add(
                ServiceCaseEvent(
                    case_id=case.id,
                    actor_id=actor,
                    event_type="external",
                    detail=f"{integration.name} cập nhật: {', '.join(changed)}",
                )
            )
        outcome = "updated" if changed else "unchanged"
    elif case is not None and event_type == "ticket.closed":
        if case.status != "resolved":
            case.status = "resolved"
            db.add(
                ServiceCaseEvent(
                    case_id=case.id,
                    actor_id=actor,
                    event_type="status",
                    detail=f"Đóng theo ticket {external_ref} trên {integration.name}",
                )
            )
        outcome = "closed"
    elif case is not None and event_type == "alarm.cleared":
        note = f"Cảnh báo {external_ref} đã hết trên {integration.name}"
        if case.status == "open":
            case.status = "resolved"
            note += " — ca chưa ai xử lý nên được đóng tự động"
        db.add(ServiceCaseEvent(case_id=case.id, actor_id=actor, event_type="external", detail=note))
        outcome = "cleared"
    if (
        case is not None
        and outcome != "stale_ignored"
        and source_updated_at is not None
        and (applied_at is None or source_updated_at > applied_at)
    ):
        case.external_updated_at = source_updated_at
    db.add(
        FieldIntegrationEvent(
            integration_id=integration.id,
            event_id=event_id,
            event_type=event_type,
            case_id=case.id if case else None,
            outcome=outcome,
        )
    )
    try:
        db.commit()
    except IntegrityError:  # cùng event_id đến song song: bản kia đã thắng
        db.rollback()
        FIELD_WEBHOOKS.labels("inbound", "duplicate").inc()
        return {"duplicate": True}
    FIELD_WEBHOOKS.labels("inbound", "stale_ignored" if outcome == "stale_ignored" else "accepted").inc()
    if pushed:
        from field import push

        push.kick()
    if case is not None and address_changed and case.latitude is None and case.address:
        # M13 Q2: CRM không gửi toạ độ → tra nền thành gợi ý chờ trưởng đội xác nhận.
        from field.geocode import schedule_case

        schedule_case(case.id)
    return {"duplicate": False, "case_id": case.id if case else None, "outcome": outcome}
