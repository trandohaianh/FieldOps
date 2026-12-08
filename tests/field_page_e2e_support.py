"""Phần không phải test của tests/test_web_field_page_e2e.py (tách ra để file test dưới 800 dòng).

- Dữ liệu giả lập (USER, CASES, ...), backend giả có trạng thái (FakeApi) và bản ghi lời gọi (Call).
- FieldPage: một tab đã đăng nhập trên /field với API giả lập; locator các vùng trên trang.
- Không import playwright: chỉ nhận đối tượng browser/page từ fixture, nên import được cả khi
  máy không cài playwright (test E2E khi đó bị skip ở fixture `pw`).
- Tên file không bắt đầu bằng test_ nên pytest không thu thập; test import nó như module cùng thư mục.
"""

from __future__ import annotations

import copy
import json
import os
import re
import urllib.request
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit

WEB_URL = os.getenv("FIELDOPS_WEB_URL", "http://localhost:3001").rstrip("/")
SCREENSHOTS = os.getenv("FIELDOPS_E2E_SCREENSHOTS", "")
NAV_TIMEOUT_MS = 180_000  # lần đầu next dev biên dịch trang có thể mất cả phút

USER = {
    "id": 7,
    "email": "truong.doi@example.test",
    "role": "user",
    "email_verified": True,
    "created_at": "2026-11-01T08:00:00Z",
    "privacy_version": "2026-11",
    "privacy_version_current": "2026-11",
}
OWNER_WS = {"id": 1, "name": "Đội FTTH Cầu Giấy", "role": "owner", "member_count": 2}
MEMBERS = [
    {"user_id": 7, "email": "truong.doi@example.test", "role": "owner"},
    {"user_id": 8, "email": "ky.thuat@example.test", "role": "member"},
]
DOCS = [{"name": "SOP-ONT-GPON.pdf", "chunks": 12, "uploaded_at": "2026-11-20T02:00:00Z"}]


def _case(case_id: int, title: str, status: str, **extra) -> dict:
    base = {
        "id": case_id,
        "workspace_id": 1,
        "created_by": 7,
        "assigned_to": None,
        "title": title,
        "customer_label": None,
        "address": None,
        "device_model": None,
        "serial_number": None,
        "symptom": "Khách báo mất mạng từ sáng.",
        "status": status,
        "created_at": "2026-12-01T01:00:00Z",
        "updated_at": "2026-12-01T01:00:00Z",
        "latitude": None,
        "longitude": None,
        "priority": "normal",
        "window_start": None,
        "window_end": None,
        "est_minutes": 60,
        "scheduled_start": None,
        "route_order": None,
        "external_source": None,
        "external_ref": None,
        "details_version": f"v{case_id}",
        "closure": None,
        "location_suggestion": None,
        "steps": [],
        "events": [],
    }
    base.update(extra)
    return base


def _step(step_id: int, title: str, status: str = "todo", **extra) -> dict:
    return {
        "id": step_id,
        "title": title,
        "instruction": "",
        "source": None,
        "status": status,
        "result_note": None,
        "position": step_id,
        "completed_by": None,
        "completed_at": None,
        **extra,
    }


def _event(event_id: int, detail: str, created_at: str) -> dict:
    return {"id": event_id, "actor_id": 7, "event_type": "note", "detail": detail, "created_at": created_at}


CASES = [
    _case(
        101,
        "Mất kết nối Internet",
        "open",
        customer_label="KH-0912",
        address="12 Trần Duy Hưng, Cầu Giấy",
        device_model="ONT HG8145V5",
        serial_number="48575443ABCD1234",
        symptom="Đèn LOS đỏ, tổng đài đã khởi động lại modem nhưng không lên.",
        steps=[
            _step(
                1,
                "Kiểm tra đèn PON",
                instruction="Đèn PON phải xanh, không nháy.",
                source="SOP-ONT-GPON.pdf",
            ),
            _step(2, "Đo công suất quang", status="done", result_note="-19 dBm"),
        ],
        events=[
            _event(1, "Tạo ca từ tổng đài", "2026-12-01T01:00:00Z"),
            _event(2, "Tổng đài đã khởi động lại modem", "2026-12-01T01:30:00Z"),
        ],
    ),
    _case(102, "Wi-Fi chập chờn", "waiting", customer_label="KH-0456", device_model="Router AX3000"),
    _case(103, "Thay dây nhảy quang", "resolved"),
]
ASSIST_ANSWER = {
    "answer": "Kiểm tra đèn LOS và vệ sinh đầu connector trước 【E1】.",
    "sources": ["SOP-ONT-GPON.pdf"],
    "answer_tier": "docs",
    "evidence": [],
    "citation_audit": None,
}


@dataclass
class Call:
    method: str
    path: str
    query: dict
    body: object


@dataclass
class FakeApi:
    """Backend giả lập có trạng thái: thao tác ghi đổi dữ liệu để lần tải lại thấy kết quả."""

    web_origin: str
    role: str = "owner"
    workspaces: list = field(default_factory=list)
    cases: list = field(default_factory=lambda: copy.deepcopy(CASES))
    members: dict = field(default_factory=lambda: {1: copy.deepcopy(MEMBERS)})
    docs: dict = field(default_factory=lambda: {1: copy.deepcopy(DOCS)})
    calls: list = field(default_factory=list)
    unexpected: list = field(default_factory=list)
    respond: dict = field(default_factory=dict)  # (METHOD, path) -> (status, body): trả lỗi theo ý test
    unreachable: bool = False  # mọi lời gọi API rớt mạng

    def __post_init__(self):
        if not self.workspaces:
            self.workspaces = [{**OWNER_WS, "role": self.role}]
        self._next_id = 500

    def _id(self) -> int:
        self._next_id += 1
        return self._next_id

    # ---------------------------------------------------------------- truy vấn cho test
    def find(self, method: str, path: str) -> list[Call]:
        return [c for c in self.calls if c.method == method and c.path == path]

    def writes(self) -> list[Call]:
        return [c for c in self.calls if c.method not in ("GET", "OPTIONS")]

    # ---------------------------------------------------------------- định tuyến
    def handle(self, route) -> None:
        request = route.request
        url = urlsplit(request.url)
        origin = f"{url.scheme}://{url.netloc}"
        path = url.path
        if origin == self.web_origin:
            if not path.startswith("/api/"):
                route.fallback()  # trang, _next, HMR của web: để web phục vụ
                return
            path = path[len("/api") :]
        method = request.method
        cors = {
            "Access-Control-Allow-Origin": self.web_origin,
            "Access-Control-Allow-Credentials": "true",
            "Access-Control-Allow-Headers": "content-type,x-requested-with,x-auth-mode,authorization",
            "Access-Control-Allow-Methods": "GET,POST,PATCH,PUT,DELETE,OPTIONS",
        }
        if method == "OPTIONS":
            route.fulfill(status=204, headers=cors)
            return
        if self.unreachable:
            route.abort("internetdisconnected")
            return
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        body = self._body(request)
        self.calls.append(Call(method, path, query, body))
        if (method, path) in self.respond:
            status, payload = self.respond[(method, path)]
        else:
            status, payload = self._dispatch(method, path, query, body)
        route.fulfill(
            status=status,
            headers={**cors, "Content-Type": "application/json"},
            body=json.dumps(payload, ensure_ascii=False),
        )

    @staticmethod
    def _body(request):
        raw = request.post_data_buffer
        if not raw:
            return None
        content_type = request.headers.get("content-type", "")
        if content_type.startswith("multipart/form-data"):
            match = re.search(rb'filename="([^"]+)"', raw)
            return {"multipart_filename": match.group(1).decode() if match else None}
        try:
            return json.loads(raw)
        except ValueError:
            return raw.decode(errors="replace")

    def _case(self, case_id: int) -> dict:
        return next(c for c in self.cases if c["id"] == case_id)

    def _dispatch(self, method: str, path: str, query: dict, body):
        parts = path.strip("/").split("/")
        if (method, path) == ("GET", "/auth/me"):
            return 200, USER
        if (method, path) == ("GET", "/auth/config"):
            return 200, {
                "google_client_id": None,
                "email_verification_required": False,
                "password_reset_enabled": False,
                "signup_mode": "invite",
            }
        if (method, path) == ("GET", "/conversations"):
            return 200, []
        if (method, path) == ("GET", "/documents"):
            ws = int(query["workspace_id"]) if "workspace_id" in query else None
            return 200, self.docs.get(ws, []) if ws else []
        if (method, path) == ("POST", "/documents/upload"):
            ws = int(query["workspace_id"])
            self.docs.setdefault(ws, []).append(
                {"name": body["multipart_filename"], "chunks": 3, "uploaded_at": "2026-12-06T03:00:00Z"}
            )
            return 200, {"ok": True}
        if (method, path) == ("GET", "/field/workspaces"):
            return 200, self.workspaces
        if (method, path) == ("POST", "/field/workspaces"):
            ws = {"id": len(self.workspaces) + 1, "name": body["name"], "role": "owner", "member_count": 1}
            self.workspaces.append(ws)
            self.members[ws["id"]] = [MEMBERS[0]]
            return 201, ws
        if (method, path) == ("GET", "/field/cases"):
            ws = int(query["workspace_id"])
            return 200, [c for c in self.cases if c["workspace_id"] == ws]
        if parts[:2] == ["field", "workspaces"] and len(parts) == 4:
            ws = int(parts[2])
            if (method, parts[3]) == ("GET", "members"):
                return 200, self.members.get(ws, [])
            if (method, parts[3]) == ("POST", "members"):
                member = {"user_id": self._id(), "email": body["email"], "role": "member"}
                self.members.setdefault(ws, []).append(member)
                return 201, member
            if (method, parts[3]) == ("POST", "cases"):
                created = _case(
                    104,
                    body["title"],
                    "open",
                    workspace_id=ws,
                    symptom=body["symptom"],
                    customer_label=body["customer_label"],
                    address=body["address"],
                    device_model=body["device_model"],
                )
                self.cases.append(created)
                return 201, created
        if parts[:2] == ["field", "cases"] and len(parts) >= 3:
            case = self._case(int(parts[2]))
            tail = parts[3:]
            if method == "PATCH" and not tail:
                for key in ("status", "assigned_to"):
                    if key in body:
                        case[key] = body[key]
                return 200, case
            if (method, tail) == ("GET", ["photos"]):
                return 200, []
            if (method, tail) == ("POST", ["steps"]):
                step = _step(self._id(), body["title"])
                case["steps"].append(step)
                return 201, step
            if method == "PATCH" and len(tail) == 2 and tail[0] == "steps":
                step = next(s for s in case["steps"] if s["id"] == int(tail[1]))
                step.update(status=body["status"], result_note=body["result_note"])
                return 200, step
            if (method, tail) == ("POST", ["events"]):
                event = _event(self._id(), body["detail"], "2026-12-06T03:00:00Z")
                case["events"].append(event)
                return 201, event
            if (method, tail) == ("POST", ["assist"]):
                return 200, ASSIST_ANSWER
        self.unexpected.append(f"{method} {path}")
        return 404, {"detail": f"E2E: chưa giả lập {method} {path}"}


def _reachable(url: str) -> bool:
    try:
        # next dev biên dịch trang ở lần gọi đầu (có thể > 30 s): chờ đủ lâu để không skip nhầm.
        with urllib.request.urlopen(url, timeout=120):  # noqa: S310 - chỉ gọi web cục bộ
            return True
    except Exception:
        return False


# Đăng nhập giả: hồ sơ + mã phiên trong localStorage (cookie phiên là việc của API, đã giả lập).
LOGIN_SCRIPT = f"""
localStorage.setItem("rag_user", {json.dumps(json.dumps(USER))});
localStorage.setItem("rag_session", "e2e-session");
"""


class FieldPage:
    """Một tab đã đăng nhập trên /field với API giả lập; kiểm lời gọi lạ khi kết thúc."""

    def __init__(self, browser, fake: FakeApi, *, width: int = 1440, height: int = 900):
        self.fake = fake
        self.context = browser.new_context(
            viewport={"width": width, "height": height},
            locale="vi-VN",
            timezone_id="Asia/Ho_Chi_Minh",
            reduced_motion="reduce",  # số liệu hiện ngay số cuối, không chờ hiệu ứng
        )
        self.context.add_init_script(LOGIN_SCRIPT)
        self.context.route("**/*", fake.handle)
        self.page = self.context.new_page()
        self.page.set_default_navigation_timeout(NAV_TIMEOUT_MS)

    def open(self):
        self.page.goto(WEB_URL + "/field")
        self.page.get_by_role("heading", name="Ca sửa hiện trường").wait_for(timeout=NAV_TIMEOUT_MS)
        return self.page

    def wait_call(self, method: str, path: str, count: int = 1) -> Call:
        for _ in range(300):
            hits = self.fake.find(method, path)
            if len(hits) >= count:
                return hits[count - 1]
            self.page.wait_for_timeout(50)
        raise AssertionError(f"Không thấy {method} {path}; đã gọi: {[(c.method, c.path) for c in self.fake.calls]}")

    def close(self):
        self.context.close()


# ---------------------------------------------------------------- vùng trên trang
def _stat(page, label: str) -> str:
    return page.locator(f"[data-stat-card][data-label='{label}'] .sr-only").text_content()


def _detail(page):
    return page.locator("section").filter(has=page.get_by_text(re.compile(r"^CA #\d+$"))).first


def _checklist(page):
    return page.get_by_role("heading", name="Checklist tại hiện trường", exact=True).locator("xpath=ancestor::div[2]")


def _log(page):
    return page.get_by_role("heading", name="Nhật ký ca sửa", exact=True).locator("xpath=ancestor::div[1]")


def _assistant(page):
    return page.get_by_text("Trợ lý theo tri thức đội", exact=True).locator("xpath=ancestor::div[1]")


def _docs(page):
    return page.locator("section").filter(has=page.get_by_role("heading", name="Tri thức dùng chung"))


def _case_button(page, title: str):
    return page.get_by_role("button").filter(has=page.get_by_text(title, exact=True))


def _status_select(page):
    return page.locator("select").filter(has=page.locator("option", has_text="Chuyển cấp"))


def _assign_select(page):
    return page.locator("select").filter(has=page.locator("option", has_text="Chưa phân công"))
