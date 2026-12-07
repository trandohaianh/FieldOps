"""Khoá bề mặt của field.integrations khi tách file ~840 dòng thành package nhiều module.

- Mọi tên cũ (kể cả tên bắt đầu bằng "_" mà test và code khác dùng) vẫn import được từ
  field.integrations, và là CHÍNH đối tượng ở module định nghĩa nó (không phải bản sao).
- monkeypatch chỉ có hiệu lực ở module mà code đọc tên lúc chạy. Vá một hằng số/hàm trên
  field.integrations (lớp re-export) không đổi gì cho code trong package, nên test xanh giả.
  Test cuối quét tests/ để chặn kiểu vá đó.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest

# Tên cấp module của field/integrations.py trước khi tách -> module định nghĩa sau khi tách.
LEGACY_NAMES = {
    "logger": "inbound",
    "router": "management",
    "public_router": "inbound",
    "MAX_SKEW_SECONDS": "inbound",
    "MAX_ATTEMPTS": "outbound",
    "CLAIM_LEASE": "outbound",
    "WEBHOOK_DEADLINE_SECONDS": "outbound",
    "MAX_RESPONSE_BYTES": "outbound",
    "MAX_INBOUND_BYTES": "inbound",
    "EVENT_TYPES": "inbound",
    "SEVERITY": "inbound",
    "sign": "security",
    "_allow_private": "security",
    "validate_outbound_url": "security",
    "_post_pinned": "security",
    "IntegrationCreate": "schemas",
    "IntegrationUpdate": "schemas",
    "_owner_member": "management",
    "_integration_for_owner": "management",
    "_inbound_url": "management",
    "_out": "management",
    "_check_assignee": "management",
    "create_integration": "management",
    "list_integrations": "management",
    "update_integration": "management",
    "rotate_secret": "management",
    "list_deliveries": "management",
    "_require_deliverable": "management",
    "retry_delivery": "management",
    "retry_dead_deliveries": "management",
    "_parse_time": "inbound",
    "_rate_ok": "inbound",
    "_apply_fields": "inbound",
    "_as_utc": "inbound",
    "inbound_event": "inbound",
    "enqueue_case_event": "outbound",
    "_backoff": "outbound",
    "_permanent_failure": "outbound",
    "_DeadlineClient": "outbound",
    "dispatch_due": "outbound",
    "_kick_lock": "outbound",
    "kick": "outbound",
    "purge_old_records": "retention",
}
SUBMODULES = sorted(set(LEGACY_NAMES.values()))


@pytest.mark.parametrize("name", sorted(LEGACY_NAMES))
def test_every_legacy_name_still_imports_from_field_integrations(name):
    from field import integrations

    assert hasattr(integrations, name), f"field.integrations.{name} không còn import được"


@pytest.mark.parametrize("name", sorted(LEGACY_NAMES))
def test_reexported_name_is_the_object_defined_in_its_submodule(name):
    from field import integrations

    module = importlib.import_module(f"field.integrations.{LEGACY_NAMES[name]}")
    assert getattr(integrations, name) is getattr(module, name)


def test_package_keeps_the_documented_contract_and_logger_name():
    from field import integrations

    # Tài liệu đầu module (luồng VÀO/RA, cửa sổ thử lại) là hợp đồng với đối tác CRM/NMS.
    assert "X-FieldOps-Signature" in integrations.__doc__ and "63,5 phút" in integrations.__doc__
    # Log của pipeline in %(name)s: giữ tên logger cũ để bộ lọc/cảnh báo theo tên không gãy.
    for sub in ("inbound", "outbound"):
        assert importlib.import_module(f"field.integrations.{sub}").logger.name == "field.integrations"


def _facade_aliases(tree: ast.AST) -> set[str]:
    aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "field":
            aliases |= {a.asname or a.name for a in node.names if a.name == "integrations"}
        elif isinstance(node, ast.Import):
            aliases |= {a.asname for a in node.names if a.name == "field.integrations" and a.asname}
    return aliases


def test_tests_patch_integration_names_where_the_code_reads_them():
    offenders = []
    for path in sorted(Path(__file__).parent.glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        aliases = _facade_aliases(tree)
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("setattr", "delattr")
                and node.args
            ):
                continue
            target = node.args[0]
            # monkeypatch.setattr(integrations, "X", ...) — vá lớp re-export, code trong package không thấy.
            if isinstance(target, ast.Name) and target.id in aliases:
                offenders.append(f"{path.name}:{node.lineno}")
            # monkeypatch.setattr("field.integrations.X", ...) với X không phải module con.
            if isinstance(target, ast.Constant) and isinstance(target.value, str):
                parts = target.value.split(".")
                if parts[:2] == ["field", "integrations"] and (len(parts) < 3 or parts[2] not in SUBMODULES):
                    offenders.append(f"{path.name}:{node.lineno}")
    assert not offenders, (
        "Vá tên trên field.integrations không có hiệu lực với code trong package; "
        f"hãy vá ở module định nghĩa (field.integrations.<{'|'.join(SUBMODULES)}>): {offenders}"
    )


# --- Cấu hình: mọi biến môi trường đọc trong backend/config.py (CLAUDE.md, quy tắc code) ---

ROOT = Path(__file__).resolve().parents[1]
WEBHOOK_SETTINGS = ("FIELD_WEBHOOK_DEADLINE_SECONDS", "FIELD_WEBHOOK_INLINE")


def test_outbound_reads_settings_from_config_not_the_environment():
    from field.integrations import outbound

    source = Path(outbound.__file__).read_text(encoding="utf-8")
    assert "os.getenv" not in source and "os.environ" not in source


def test_webhook_deadline_comes_from_config():
    import config
    from field.integrations import outbound

    assert outbound.WEBHOOK_DEADLINE_SECONDS == config.FIELD_WEBHOOK_DEADLINE_SECONDS


def test_kick_follows_the_inline_flag_in_config(monkeypatch):
    import threading

    from field.integrations import outbound

    started = []

    class FakeThread:
        def __init__(self, target, name, daemon):
            started.append(name)

        def start(self):
            pass  # Không chạy luồng thật: kick() sẽ mở CSDL.

    monkeypatch.setattr(outbound, "threading", SimpleNamespace(Thread=FakeThread, Lock=threading.Lock))
    monkeypatch.setattr("config.FIELD_WEBHOOK_INLINE", False)
    outbound.kick()
    assert started == []
    monkeypatch.setattr("config.FIELD_WEBHOOK_INLINE", True)
    try:
        outbound.kick()
    finally:
        if outbound._kick_lock.locked():
            outbound._kick_lock.release()  # Luồng giả không chạy nên không tự nhả khoá.
    assert started == ["webhook-kick"]


def test_env_example_lists_the_webhook_settings():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    for name in WEBHOOK_SETTINGS:
        assert f"\n{name}=" in text, name
