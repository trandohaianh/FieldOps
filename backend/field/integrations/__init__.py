"""Tích hợp CRM (ticket khách hàng) và NMS (cảnh báo mạng) với ca hiện trường.

VÀO — POST /public/field/integrations/{public_id}/events
    Header  X-FieldOps-Timestamp: <unix giây>
            X-FieldOps-Signature: sha256=<hex HMAC-SHA256(secret, "<timestamp>.<raw body>")>
    Body    {"event_id": "...", "type": "ticket.created|ticket.updated|ticket.closed|alarm.raised|alarm.cleared",
             "external_ref": "TCK-1234", "data": {"title", "description", "customer", "address", "latitude",
             "longitude", "priority"|"severity", "device_model", "serial_number", "window_start", "window_end"}}
    - Chữ ký sai/lệch giờ > 5 phút -> 401; cùng event_id gửi lại -> 200 duplicate (không tạo trùng).
    - F5-A (chủ dự án chọn 23/11): "updated_at" (ISO 8601, ở gốc body hoặc trong data) là thời điểm
      bản ghi đổi trên CRM/NMS. Sự kiện có updated_at CŨ HƠN bản đã áp dụng cho ca -> 200
      outcome "stale_ignored", không đổi gì (sự kiện đến trễ/sai thứ tự không ghi đè dữ liệu mới);
      bằng nhau -> xử lý lại, kết quả idempotent; không gửi updated_at -> xử lý như trước.
    - created/raised: tạo ca mới (hoặc cập nhật nếu external_ref đã có); updated: cập nhật trường;
      ticket.closed: đóng ca; alarm.cleared: ghi sự kiện, chỉ tự đóng nếu chưa ai bắt đầu xử lý.

RA — khi ca có nguồn từ một kết nối đổi trạng thái/người phụ trách/lịch: một bản ghi outbox
    (field_webhook_deliveries) được gửi tới outbound_url với cùng kiểu chữ ký. Lỗi -> thử lại
    với backoff 30s·2^(n-1) ±20% jitter (30 s, 1, 2, 4, 8, 16, 32 phút), sau 8 lần gửi ->
    dead-letter (xem và gửi lại trong giao diện). Tổng cửa sổ thử lại chỉ ~63,5 phút (±20%:
    ~51–76 phút) kể từ lần gửi đầu; đối tác sập lâu hơn thì phải gửi lại bằng tay (F4-A, chủ dự
    án chọn 23/11): GET .../deliveries?status=dead liệt kê, POST .../deliveries/{id}/retry gửi lại
    một lượt, POST .../deliveries/retry-dead gửi lại tất cả; gauge fieldops_field_webhook_deliveries
    {status="dead"} + cảnh báo trong monitoring/alerts báo khi có lượt dead mới.
    Lỗi 4xx vĩnh viễn (trừ 408/429) -> dead ngay.
    Mỗi lần gửi có hạn chót tổng WEBHOOK_DEADLINE_SECONDS và chỉ đọc tối đa 4 KB phản hồi.
    URL ra phải là https và không trỏ vào mạng nội bộ (chống SSRF).

Bố cục package (tách từ một file ~840 dòng ngày 06/12/2026, hành vi không đổi):
    security.py    ký HMAC (sign), chặn SSRF (validate_outbound_url), POST ghim IP
    schemas.py     IntegrationCreate / IntegrationUpdate
    management.py  router /field/...: API quản lý kết nối và outbox cho trưởng đội
    inbound.py     public_router /public/field/...: nhận sự kiện CRM/NMS
    outbound.py    outbox báo ngược: enqueue_case_event, dispatch_due, kick
    retention.py   purge_old_records
Mọi tên cũ vẫn import được từ field.integrations (re-export bên dưới) cho code và test cũ.
Code trong package gọi chéo qua tên module (outbound.kick(), security.sign(...)), nên test cần
vá một tên thì vá ở module định nghĩa nó: vá trên field.integrations không có hiệu lực
(tests/test_field_integrations_package.py chặn kiểu vá đó).
"""

# Test cũ vá integrations.socket.getaddrinfo: đó là module socket dùng chung nên vẫn có hiệu lực.
import socket  # noqa: F401

from field.integrations.inbound import (
    EVENT_TYPES,
    MAX_INBOUND_BYTES,
    MAX_SKEW_SECONDS,
    SEVERITY,
    _apply_fields,
    _as_utc,
    _parse_time,
    _rate_ok,
    inbound_event,
    logger,
    public_router,
)
from field.integrations.management import (
    _check_assignee,
    _inbound_url,
    _integration_for_owner,
    _out,
    _owner_member,
    _require_deliverable,
    create_integration,
    list_deliveries,
    list_integrations,
    retry_dead_deliveries,
    retry_delivery,
    rotate_secret,
    router,
    update_integration,
)
from field.integrations.outbound import (
    CLAIM_LEASE,
    MAX_ATTEMPTS,
    MAX_RESPONSE_BYTES,
    WEBHOOK_DEADLINE_SECONDS,
    _backoff,
    _DeadlineClient,
    _kick_lock,
    _permanent_failure,
    dispatch_due,
    enqueue_case_event,
    kick,
)
from field.integrations.retention import purge_old_records
from field.integrations.schemas import IntegrationCreate, IntegrationUpdate
from field.integrations.security import _allow_private, _post_pinned, sign, validate_outbound_url

__all__ = [
    "CLAIM_LEASE",
    "EVENT_TYPES",
    "MAX_ATTEMPTS",
    "MAX_INBOUND_BYTES",
    "MAX_RESPONSE_BYTES",
    "MAX_SKEW_SECONDS",
    "SEVERITY",
    "WEBHOOK_DEADLINE_SECONDS",
    "IntegrationCreate",
    "IntegrationUpdate",
    "_DeadlineClient",
    "_allow_private",
    "_apply_fields",
    "_as_utc",
    "_backoff",
    "_check_assignee",
    "_inbound_url",
    "_integration_for_owner",
    "_kick_lock",
    "_out",
    "_owner_member",
    "_parse_time",
    "_permanent_failure",
    "_post_pinned",
    "_rate_ok",
    "_require_deliverable",
    "create_integration",
    "dispatch_due",
    "enqueue_case_event",
    "inbound_event",
    "kick",
    "list_deliveries",
    "list_integrations",
    "logger",
    "public_router",
    "purge_old_records",
    "retry_dead_deliveries",
    "retry_delivery",
    "rotate_secret",
    "router",
    "sign",
    "update_integration",
    "validate_outbound_url",
]
