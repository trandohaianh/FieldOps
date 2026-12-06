"""API quản lý kết nối CRM/NMS cho trưởng đội: tạo, sửa, xoay khoá, xem và gửi lại outbox."""

from __future__ import annotations

import secrets
from collections import defaultdict
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from auth.schemas import CurrentUser
from database import get_db
from dependencies import get_current_user
from field.integrations import outbound, security
from field.integrations.schemas import IntegrationCreate, IntegrationUpdate
from field.models import (
    FieldIntegration,
    FieldIntegrationEvent,
    FieldWebhookDelivery,
    FieldWorkspaceMember,
)

router = APIRouter(prefix="/field", tags=["field integrations"])


def _owner_member(db: Session, workspace_id: int, user_id: int) -> FieldWorkspaceMember:
    member = db.scalar(
        select(FieldWorkspaceMember).where(
            FieldWorkspaceMember.workspace_id == workspace_id, FieldWorkspaceMember.user_id == user_id
        )
    )
    if not member:
        raise HTTPException(status_code=404, detail="Không tìm thấy đội")
    if member.role != "owner":
        raise HTTPException(status_code=403, detail="Chỉ trưởng đội quản lý kết nối")
    return member


def _integration_for_owner(db: Session, integration_id: int, user_id: int) -> FieldIntegration:
    integration = db.get(FieldIntegration, integration_id)
    if not integration:
        raise HTTPException(status_code=404, detail="Không tìm thấy kết nối")
    _owner_member(db, integration.workspace_id, user_id)
    return integration


def _inbound_url(integration: FieldIntegration) -> str:
    from config import API_PUBLIC_URL

    return f"{API_PUBLIC_URL.rstrip('/')}/public/field/integrations/{integration.public_id}/events"


def _out(db: Session, integration: FieldIntegration, secret: str | None = None) -> dict:
    counts = defaultdict(int)
    for status in db.scalars(
        select(FieldWebhookDelivery.status).where(FieldWebhookDelivery.integration_id == integration.id)
    ).all():
        counts[status] += 1
    last_in = db.scalar(
        select(FieldIntegrationEvent.received_at)
        .where(FieldIntegrationEvent.integration_id == integration.id)
        .order_by(FieldIntegrationEvent.id.desc())
        .limit(1)
    )
    out = {
        "id": integration.id,
        "name": integration.name,
        "kind": integration.kind,
        "inbound_url": _inbound_url(integration),
        "outbound_url": integration.outbound_url,
        "default_assignee": integration.default_assignee,
        "is_active": integration.is_active,
        "deliveries": dict(counts),
        "last_inbound_at": last_in,
    }
    if secret:
        out["secret"] = secret  # chỉ trả MỘT lần khi tạo / xoay khoá
    return out


def _check_assignee(db: Session, workspace_id: int, user_id: int | None) -> None:
    if user_id is not None and not db.scalar(
        select(FieldWorkspaceMember).where(
            FieldWorkspaceMember.workspace_id == workspace_id, FieldWorkspaceMember.user_id == user_id
        )
    ):
        raise HTTPException(status_code=422, detail="Người nhận mặc định không thuộc đội")


@router.post("/workspaces/{workspace_id}/integrations", status_code=201)
def create_integration(
    workspace_id: int,
    body: IntegrationCreate,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _owner_member(db, workspace_id, user.id)
    if body.outbound_url:
        try:
            security.validate_outbound_url(body.outbound_url)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    _check_assignee(db, workspace_id, body.default_assignee)
    secret = secrets.token_urlsafe(32)
    integration = FieldIntegration(
        workspace_id=workspace_id,
        name=body.name.strip(),
        kind=body.kind,
        public_id=secrets.token_urlsafe(18),
        secret=secret,
        outbound_url=body.outbound_url,
        default_assignee=body.default_assignee,
        created_by=user.id,
    )
    db.add(integration)
    db.commit()
    db.refresh(integration)
    return _out(db, integration, secret)


@router.get("/workspaces/{workspace_id}/integrations")
def list_integrations(workspace_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    _owner_member(db, workspace_id, user.id)
    rows = db.scalars(
        select(FieldIntegration).where(FieldIntegration.workspace_id == workspace_id).order_by(FieldIntegration.id)
    ).all()
    return [_out(db, row) for row in rows]


@router.patch("/integrations/{integration_id}")
def update_integration(
    integration_id: int,
    body: IntegrationUpdate,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    integration = _integration_for_owner(db, integration_id, user.id)
    if "outbound_url" in body.model_fields_set:
        if body.outbound_url:
            try:
                security.validate_outbound_url(body.outbound_url)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        integration.outbound_url = body.outbound_url or None
    if body.is_active is not None:
        integration.is_active = body.is_active
    if "default_assignee" in body.model_fields_set:
        _check_assignee(db, integration.workspace_id, body.default_assignee)
        integration.default_assignee = body.default_assignee
    db.commit()
    return _out(db, integration)


@router.post("/integrations/{integration_id}/rotate-secret")
def rotate_secret(integration_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    integration = _integration_for_owner(db, integration_id, user.id)
    integration.secret = secrets.token_urlsafe(32)
    db.commit()
    return _out(db, integration, integration.secret)


@router.get("/integrations/{integration_id}/deliveries")
def list_deliveries(
    integration_id: int,
    status: str | None = None,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _integration_for_owner(db, integration_id, user.id)
    query = select(FieldWebhookDelivery).where(FieldWebhookDelivery.integration_id == integration_id)
    if status:
        query = query.where(FieldWebhookDelivery.status == status)
    rows = db.scalars(query.order_by(FieldWebhookDelivery.id.desc()).limit(100)).all()
    return [
        {
            "id": r.id,
            "event_type": r.event_type,
            "status": r.status,
            "attempts": r.attempts,
            "next_attempt_at": r.next_attempt_at,
            "last_error": r.last_error,
            "response_code": r.response_code,
            "created_at": r.created_at,
            "delivered_at": r.delivered_at,
        }
        for r in rows
    ]


def _require_deliverable(integration: FieldIntegration) -> None:
    """Gửi lại khi kết nối đang tắt / chưa có URL chỉ làm lượt gửi thành dead lần nữa ngay lập tức."""
    if not integration.is_active or not integration.outbound_url:
        raise HTTPException(status_code=409, detail="Kết nối đang tắt hoặc chưa có URL báo ngược — bật/điền URL trước")


@router.post("/integrations/{integration_id}/deliveries/{delivery_id}/retry")
def retry_delivery(
    integration_id: int, delivery_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
):
    from metrics import FIELD_WEBHOOKS

    integration = _integration_for_owner(db, integration_id, user.id)
    delivery = db.get(FieldWebhookDelivery, delivery_id)
    if not delivery or delivery.integration_id != integration_id:
        raise HTTPException(status_code=404, detail="Không tìm thấy lượt gửi")
    if delivery.status == "delivered":
        # Gửi lại một sự kiện đã giao thành công sẽ tạo bản trùng phía CRM.
        raise HTTPException(status_code=409, detail="Lượt gửi này đã thành công, không cần gửi lại")
    _require_deliverable(integration)
    delivery.status, delivery.attempts = "pending", 0
    delivery.next_attempt_at = datetime.now(UTC)
    db.commit()
    FIELD_WEBHOOKS.labels("outbound", "manual_retry").inc()
    outbound.kick()
    return {"id": delivery.id, "status": delivery.status}


@router.post("/integrations/{integration_id}/deliveries/retry-dead")
def retry_dead_deliveries(
    integration_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
):
    """F4-A: sau khi CRM sập quá cửa sổ ~1 giờ, đưa MỌI lượt dead của kết nối về hàng đợi một lần.

    Mỗi lượt được thêm một cửa sổ 8 lần thử mới. Thứ tự gửi giữ theo id (thứ tự sự kiện gốc).
    """
    from metrics import FIELD_WEBHOOKS

    integration = _integration_for_owner(db, integration_id, user.id)
    _require_deliverable(integration)
    requeued = db.execute(
        update(FieldWebhookDelivery)
        .where(FieldWebhookDelivery.integration_id == integration_id, FieldWebhookDelivery.status == "dead")
        .values(status="pending", attempts=0, next_attempt_at=datetime.now(UTC))
        .execution_options(synchronize_session=False)
    ).rowcount
    db.commit()
    if requeued:
        FIELD_WEBHOOKS.labels("outbound", "manual_retry").inc(requeued)
        outbound.kick()
    return {"requeued": requeued or 0}
