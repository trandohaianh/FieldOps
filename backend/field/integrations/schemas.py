"""Schema của API quản lý kết nối CRM/NMS."""

from __future__ import annotations

from pydantic import BaseModel, Field


class IntegrationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    kind: str = Field(default="crm", pattern="^(crm|nms)$")
    outbound_url: str | None = Field(default=None, max_length=500)
    default_assignee: int | None = None


class IntegrationUpdate(BaseModel):
    outbound_url: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None
    default_assignee: int | None = None
