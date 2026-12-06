"""E2E màn "Ca sửa hiện trường" (frontend/app/(app)/field/page.tsx) trên trình duyệt thật.

Khoá hành vi của màn trước khi tách page.tsx thành component nhỏ: dữ liệu hiển thị, mọi lời gọi
API (đường dẫn + nội dung gửi), hàng đợi offline, quyền trưởng đội/thành viên, trạng thái lỗi/rỗng
và bố cục màn rộng lẫn 375 px.

- API được GIẢ LẬP trong trình duyệt (Playwright route): không cần backend, tài khoản thật hay
  dữ liệu trong data/. Lời gọi API nào không có trong bộ giả lập -> test đỏ (bắt thay đổi ngầm).
- Chỉ cần web đang chạy. Nên mở một web riêng trỏ API vào cổng không có gì, để lỡ có lời gọi
  lọt qua cũng không chạm backend thật:
      $env:NEXT_PUBLIC_API_URL = "http://127.0.0.1:8799"
      cd frontend; node node_modules/next/dist/bin/next dev -p 3005
  rồi chạy bằng một Python có cài playwright + pytest (venv của backend không có playwright):
      $env:FIELDOPS_WEB_URL = "http://localhost:3005"
      python -m pytest --noconftest tests/test_web_field_page_e2e.py -p no:cacheprovider
  Đặt FIELDOPS_E2E_SCREENSHOTS=<thư mục> để lưu ảnh chụp màn rộng và 375 px.
- Không có playwright hoặc web chưa chạy -> bỏ qua (skip), giống tests/test_web_ui_lively.py.
"""

from __future__ import annotations

import copy
import json
import os
import re
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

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


# ============================================================================ hạ tầng Playwright
def _reachable(url: str) -> bool:
    try:
        # next dev biên dịch trang ở lần gọi đầu (có thể > 30 s): chờ đủ lâu để không skip nhầm.
        with urllib.request.urlopen(url, timeout=120):  # noqa: S310 - chỉ gọi web cục bộ
            return True
    except Exception:
        return False


@pytest.fixture(scope="module")
def pw():
    sync_api = pytest.importorskip("playwright.sync_api")
    if not _reachable(WEB_URL + "/login"):
        pytest.skip(f"Web ({WEB_URL}) chưa chạy")
    sync_api.expect.set_options(timeout=15_000)
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def expect(pw):
    from playwright.sync_api import expect as pw_expect

    return pw_expect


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


@pytest.fixture
def open_field(pw):
    opened: list[FieldPage] = []

    def factory(fake: FakeApi | None = None, **kwargs) -> FieldPage:
        fp = FieldPage(pw, fake or FakeApi(web_origin=WEB_URL), **kwargs)
        opened.append(fp)
        return fp

    yield factory
    for fp in opened:
        fp.close()
    leaked = [entry for fp in opened for entry in fp.fake.unexpected]
    assert not leaked, f"Màn ca gọi API chưa có trong bộ giả lập (hành vi đổi?): {leaked}"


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


# ============================================================================ hiển thị
def test_loads_team_cases_and_selects_the_first_case(open_field, expect):
    fp = open_field()
    page = fp.open()
    expect(_detail(page)).to_contain_text("CA #101")

    assert {label: _stat(page, label) for label in ("Ca đang hoạt động", "Chờ khách hàng", "Đã hoàn tất")} == {
        "Ca đang hoạt động": "2",
        "Chờ khách hàng": "1",
        "Đã hoàn tất": "1",
    }
    assert _stat(page, "Thành viên đội") == "2"
    expect(page.get_by_role("progressbar", name="Tỉ lệ ca đã hoàn tất")).to_have_attribute("aria-valuenow", "33")

    expect(page.get_by_text("3 ca trong workspace")).to_be_visible()
    for title, label in (
        ("Mất kết nối Internet", "Mới tiếp nhận"),
        ("Wi-Fi chập chờn", "Chờ khách hàng"),
        ("Thay dây nhảy quang", "Đã hoàn tất"),
    ):
        expect(_case_button(page, title)).to_contain_text(label)
    expect(_case_button(page, "Mất kết nối Internet")).to_contain_text("#101 · KH-0912")
    expect(_case_button(page, "Mất kết nối Internet")).to_contain_text("1/2 bước")
    expect(_case_button(page, "Thay dây nhảy quang")).to_contain_text("Chưa xác định thiết bị")

    detail = _detail(page)
    expect(detail.get_by_role("heading", name="Mất kết nối Internet")).to_be_visible()
    for text in (
        "KH-0912 · ONT HG8145V5",
        "S/N 48575443ABCD1234",
        "12 Trần Duy Hưng, Cầu Giấy",
        "Đèn LOS đỏ, tổng đài đã khởi động lại modem nhưng không lên.",
        "Đèn PON phải xanh, không nháy.",
        "Nguồn: SOP-ONT-GPON.pdf",
    ):
        expect(detail).to_contain_text(text)
    expect(_checklist(page)).to_contain_text("1/2 hoàn tất")
    expect(_status_select(page)).to_have_value("open")
    expect(_assign_select(page)).to_have_value("")
    log = _log(page).inner_text()
    assert log.index("Tổng đài đã khởi động lại modem") < log.index("Tạo ca từ tổng đài"), "nhật ký mới nhất lên đầu"

    expect(_docs(page)).to_contain_text("1 tài liệu trong kho của đội")
    expect(_docs(page)).to_contain_text("SOP-ONT-GPON.pdf12")
    expect(page.get_by_text("2 thành viên trong đội")).to_be_visible()
    # Trưởng đội thấy các công cụ quản lý.
    for text in ("Nạp SOP/manual", "Thêm thành viên"):
        expect(page.get_by_text(text, exact=True)).to_be_visible()
    expect(detail.get_by_role("button", name="Sửa thông tin ca")).to_be_visible()
    for heading in ("Điều phối", "Ảnh hiện trường"):
        expect(detail.get_by_role("heading", name=heading, exact=True)).to_be_visible()
    expect(page.locator("main header select")).to_have_value("1")
    assert page.evaluate("localStorage.getItem('field_workspace_id')") == "1"

    reads = {(c.path, tuple(sorted(c.query.items()))) for c in fp.fake.calls if c.method == "GET"}
    assert {
        ("/field/workspaces", ()),
        ("/field/cases", (("workspace_id", "1"),)),
        ("/field/workspaces/1/members", ()),
        ("/documents", (("workspace_id", "1"),)),
        ("/field/cases/101/photos", ()),
    } <= reads
    assert fp.fake.writes() == [], "chỉ mở màn thì không được ghi gì"


def test_selecting_another_case_and_refresh(open_field, expect):
    fp = open_field()
    page = fp.open()
    _case_button(page, "Wi-Fi chập chờn").click()
    detail = _detail(page)
    expect(detail).to_contain_text("CA #102")
    expect(detail).to_contain_text("KH-0456 · Router AX3000")
    expect(_checklist(page)).to_contain_text("0/0 hoàn tất")
    expect(_status_select(page)).to_have_value("waiting")
    fp.wait_call("GET", "/field/cases/102/photos")

    before = len(fp.fake.find("GET", "/field/cases"))
    page.get_by_role("button", name="Làm mới").click()
    fp.wait_call("GET", "/field/cases", count=before + 1)
    expect(_detail(page)).to_contain_text("CA #102")  # làm mới giữ ca đang chọn


def test_empty_team_shows_empty_states(open_field, expect):
    fp = open_field(FakeApi(web_origin=WEB_URL, cases=[]))
    page = fp.open()
    expect(page.get_by_text("Chưa có ca sửa")).to_be_visible()
    expect(page.get_by_role("heading", name="Chi tiết ca sửa")).to_be_visible()
    expect(page.get_by_text("0 ca trong workspace")).to_be_visible()
    assert _stat(page, "Ca đang hoạt động") == "0"
    expect(page.get_by_role("progressbar", name="Tỉ lệ ca đã hoàn tất")).to_have_count(0)


def test_api_error_is_shown_to_the_user(open_field, expect):
    fake = FakeApi(web_origin=WEB_URL)
    fake.respond[("GET", "/field/workspaces")] = (500, {"detail": "Máy chủ đang bảo trì"})
    page = open_field(fake).open()
    expect(page.locator("main [role=alert]")).to_contain_text("Máy chủ đang bảo trì")


def test_member_role_hides_owner_only_controls(open_field, expect):
    fp = open_field(FakeApi(web_origin=WEB_URL, role="member"))
    page = fp.open()
    detail = _detail(page)
    expect(detail).to_contain_text("CA #101")
    expect(detail.get_by_role("heading", name="Ảnh hiện trường")).to_be_visible()
    expect(page.get_by_placeholder("Thêm bước checklist...")).to_be_visible()
    expect(page.get_by_placeholder("Ghi nhận kết quả hiện trường...")).to_be_visible()
    for text in ("Nạp SOP/manual", "Thêm thành viên"):
        expect(page.get_by_text(text, exact=True)).to_have_count(0)
    expect(detail.get_by_role("button", name="Sửa thông tin ca")).to_have_count(0)
    expect(detail.get_by_role("heading", name="Điều phối", exact=True)).to_have_count(0)


# ============================================================================ thao tác
def test_create_case_posts_trimmed_form_and_selects_the_new_case(open_field, expect):
    fp = open_field()
    page = fp.open()
    page.get_by_role("button", name="Tạo ca sửa").click()
    form = page.locator("form").filter(has=page.get_by_role("heading", name="Phiếu ca sửa mới"))
    form.get_by_label("Tiêu đề *").fill("  Mất tín hiệu truyền hình  ")
    form.get_by_label("Model thiết bị").fill(" STB X1 ")
    form.get_by_label("Địa chỉ").fill("5 Láng Hạ")
    form.get_by_label("Triệu chứng và thông tin tổng đài bàn giao *").fill("  Màn hình báo mất tín hiệu  ")
    form.get_by_role("button", name="Tạo ca", exact=True).click()

    call = fp.wait_call("POST", "/field/workspaces/1/cases")
    assert call.body == {
        "title": "Mất tín hiệu truyền hình",
        "symptom": "Màn hình báo mất tín hiệu",
        "customer_label": None,
        "address": "5 Láng Hạ",
        "device_model": "STB X1",
    }
    expect(page.get_by_role("heading", name="Phiếu ca sửa mới")).to_have_count(0)
    expect(_detail(page)).to_contain_text("CA #104")
    expect(page.get_by_text("4 ca trong workspace")).to_be_visible()


def test_closing_the_new_case_form_does_not_post(open_field, expect):
    fp = open_field()
    page = fp.open()
    page.get_by_role("button", name="Tạo ca sửa").click()
    expect(page.get_by_role("heading", name="Phiếu ca sửa mới")).to_be_visible()
    page.locator("form").get_by_role("button", name="Đóng", exact=True).click()
    expect(page.get_by_role("heading", name="Phiếu ca sửa mới")).to_have_count(0)
    assert fp.fake.writes() == []


def test_drafts_survive_closing_the_form_and_switching_cases(open_field, expect):
    """Bản nháp nằm ở cấp trang: đóng/mở lại form hay đổi ca không làm mất chữ đang gõ."""
    fp = open_field()
    page = fp.open()
    page.get_by_role("button", name="Tạo ca sửa").click()
    page.get_by_label("Tiêu đề *").fill("Ca đang soạn dở")
    page.locator("form").get_by_role("button", name="Đóng", exact=True).click()
    page.get_by_role("button", name="Tạo ca sửa").click()
    expect(page.get_by_label("Tiêu đề *")).to_have_value("Ca đang soạn dở")

    page.get_by_placeholder("Ghi nhận kết quả hiện trường...").fill("Nháp ghi chú")
    page.get_by_placeholder("Thêm bước checklist...").fill("Nháp bước")
    page.get_by_placeholder("Hỏi về bước kiểm tra tiếp theo...").fill("Nháp câu hỏi")
    _case_button(page, "Wi-Fi chập chờn").click()
    expect(_detail(page)).to_contain_text("CA #102")
    expect(page.get_by_placeholder("Ghi nhận kết quả hiện trường...")).to_have_value("Nháp ghi chú")
    expect(page.get_by_placeholder("Thêm bước checklist...")).to_have_value("Nháp bước")
    expect(page.get_by_placeholder("Hỏi về bước kiểm tra tiếp theo...")).to_have_value("Nháp câu hỏi")
    assert fp.fake.writes() == []


def test_status_change_is_sent_with_an_action_id(open_field, expect):
    fp = open_field()
    page = fp.open()
    _status_select(page).select_option("in_progress")
    call = fp.wait_call("PATCH", "/field/cases/101")
    assert call.body["status"] == "in_progress" and set(call.body) == {"status", "client_action_id"}
    assert isinstance(call.body["client_action_id"], str) and len(call.body["client_action_id"]) >= 8
    expect(_case_button(page, "Mất kết nối Internet")).to_contain_text("Đang xử lý")
    expect(_status_select(page)).to_have_value("in_progress")


def test_choosing_resolved_opens_the_closure_dialog_instead_of_patching(open_field, expect):
    fp = open_field()
    page = fp.open()
    _status_select(page).select_option("resolved")
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("Biên bản đóng ca #101")
    assert fp.fake.find("PATCH", "/field/cases/101") == [], "đóng ca phải qua biên bản (M12)"
    dialog.get_by_role("button", name="Đóng hộp thoại").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    assert fp.fake.writes() == []


def test_checklist_tick_add_step_and_note(open_field, expect):
    fp = open_field()
    page = fp.open()
    checklist = _checklist(page)

    checklist.get_by_role("button").filter(has_text="Kiểm tra đèn PON").click()
    tick = fp.wait_call("PATCH", "/field/cases/101/steps/1")
    assert tick.body["status"] == "done" and tick.body["result_note"] == "Xác nhận hoàn tất tại hiện trường"
    assert tick.body["client_action_id"]
    expect(checklist).to_contain_text("2/2 hoàn tất")

    checklist.get_by_role("button").filter(has_text="Đo công suất quang").click()
    untick = fp.wait_call("PATCH", "/field/cases/101/steps/2")
    assert untick.body["status"] == "todo" and untick.body["result_note"] is None
    expect(checklist).to_contain_text("1/2 hoàn tất")

    page.get_by_placeholder("Thêm bước checklist...").fill("  Vệ sinh đầu connector ")
    page.get_by_role("button", name="Thêm bước").click()
    added = fp.wait_call("POST", "/field/cases/101/steps")
    assert added.body["title"] == "Vệ sinh đầu connector" and added.body["client_action_id"]
    expect(page.get_by_placeholder("Thêm bước checklist...")).to_have_value("")
    expect(checklist).to_contain_text("Vệ sinh đầu connector")
    expect(checklist).to_contain_text("1/3 hoàn tất")

    page.get_by_placeholder("Ghi nhận kết quả hiện trường...").fill("Đã thay dây nhảy, đèn PON xanh")
    page.get_by_role("button", name="Lưu ghi chú").click()
    note = fp.wait_call("POST", "/field/cases/101/events")
    assert note.body["detail"] == "Đã thay dây nhảy, đèn PON xanh" and note.body["client_action_id"]
    expect(page.get_by_placeholder("Ghi nhận kết quả hiện trường...")).to_have_value("")
    log = _log(page)
    expect(log).to_contain_text("Đã thay dây nhảy, đèn PON xanh")
    assert log.inner_text().index("Đã thay dây nhảy") < log.inner_text().index("Tổng đài đã khởi động lại modem")


def test_blank_step_and_note_are_not_sent(open_field, expect):
    fp = open_field()
    page = fp.open()
    page.get_by_placeholder("Thêm bước checklist...").fill("   ")
    page.get_by_role("button", name="Thêm bước").click()
    page.get_by_placeholder("Ghi nhận kết quả hiện trường...").fill("  ")
    page.get_by_role("button", name="Lưu ghi chú").click()
    page.wait_for_timeout(500)
    assert fp.fake.writes() == []


def test_assigning_a_member_patches_the_case(open_field, expect):
    fp = open_field()
    page = fp.open()
    _assign_select(page).select_option(label="ky.thuat@example.test")
    call = fp.wait_call("PATCH", "/field/cases/101")
    assert call.body == {"assigned_to": 8}
    expect(_assign_select(page)).to_have_value("8")
    _assign_select(page).select_option("")
    assert fp.wait_call("PATCH", "/field/cases/101", count=2).body == {"assigned_to": None}


def test_assistant_answer_shows_sources_and_answer_tier(open_field, expect):
    fp = open_field()
    page = fp.open()
    page.get_by_placeholder("Hỏi về bước kiểm tra tiếp theo...").fill("  Đèn LOS đỏ thì làm gì?  ")
    _assistant(page).get_by_role("button", name="Hỏi trợ lý").click()
    call = fp.wait_call("POST", "/field/cases/101/assist")
    assert call.body == {"question": "Đèn LOS đỏ thì làm gì?"}
    block = _assistant(page)
    expect(block).to_contain_text("vệ sinh đầu connector")
    expect(block).to_contain_text("Nguồn: SOP-ONT-GPON.pdf")
    expect(block).to_contain_text("Trả lời từ tài liệu — không dùng AI")
    # Đổi ca thì câu trả lời của ca trước biến mất.
    _case_button(page, "Wi-Fi chập chờn").click()
    expect(_detail(page)).to_contain_text("CA #102")
    expect(_assistant(page)).not_to_contain_text("vệ sinh đầu connector")
    expect(_assistant(page)).not_to_contain_text("Nguồn:")


def test_owner_adds_member_uploads_sop_and_creates_team(open_field, expect):
    fp = open_field()
    page = fp.open()

    page.get_by_placeholder("Email tài khoản đã đăng ký").fill(" moi@example.test ")
    page.get_by_role("button", name="Thêm thành viên").click()
    assert fp.wait_call("POST", "/field/workspaces/1/members").body == {"email": "moi@example.test"}
    expect(page.get_by_text("3 thành viên trong đội")).to_be_visible()
    expect(page.get_by_placeholder("Email tài khoản đã đăng ký")).to_have_value("")

    page.locator("input[type=file][accept='.pdf,.docx,.txt,.png,.jpg,.jpeg,.webp']").set_input_files(
        files=[{"name": "SOP-Wifi.txt", "mimeType": "text/plain", "buffer": "Bước 1: kiểm tra kênh.".encode()}]
    )
    upload = fp.wait_call("POST", "/documents/upload")
    assert upload.query == {"workspace_id": "1"} and upload.body == {"multipart_filename": "SOP-Wifi.txt"}
    expect(page.get_by_text("2 tài liệu trong kho của đội")).to_be_visible()

    page.once("dialog", lambda dialog: dialog.accept("  Đội Thanh Xuân "))
    page.get_by_role("button", name="Tạo đội").click()
    assert fp.wait_call("POST", "/field/workspaces").body == {"name": "Đội Thanh Xuân"}
    expect(page.locator("main header select")).to_have_value("2")
    expect(page.get_by_text("Chưa có ca sửa")).to_be_visible()
    assert page.evaluate("localStorage.getItem('field_workspace_id')") == "2"

    page.locator("main header select").select_option("1")
    expect(_detail(page)).to_contain_text("CA #101")
    assert page.evaluate("localStorage.getItem('field_workspace_id')") == "1"


def test_cancelled_team_prompt_creates_nothing(open_field):
    fp = open_field()
    page = fp.open()
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.get_by_role("button", name="Tạo đội").click()
    page.wait_for_timeout(500)
    assert fp.fake.writes() == []


# ============================================================================ offline
def test_offline_note_is_queued_then_sent_when_back_online(open_field, expect):
    fp = open_field()
    page = fp.open()
    expect(_detail(page)).to_contain_text("CA #101")
    fp.context.set_offline(True)
    status = page.get_by_role("status").filter(has_text="Đang mất kết nối")
    expect(status).to_contain_text("máy sẽ tự gửi lên khi có sóng trở lại")

    page.get_by_placeholder("Ghi nhận kết quả hiện trường...").fill("Đo lại công suất: -21 dBm")
    page.get_by_role("button", name="Lưu ghi chú").click()
    expect(status).to_contain_text('"Ghi nhận kết quả" đã lưu trong máy')
    expect(page.get_by_placeholder("Ghi nhận kết quả hiện trường...")).to_have_value("")
    assert fp.fake.find("POST", "/field/cases/101/events") == []

    fp.context.set_offline(False)
    sent = fp.wait_call("POST", "/field/cases/101/events")
    assert sent.body["detail"] == "Đo lại công suất: -21 dBm" and sent.body["client_action_id"]
    synced = page.get_by_role("status").filter(has_text="Đã đồng bộ")
    expect(synced).to_contain_text("Đã gửi 1 thao tác đã lưu.")
    expect(_log(page)).to_contain_text("Đo lại công suất: -21 dBm")


def test_rejected_replay_is_listed_for_review_and_can_be_dropped(open_field, expect):
    fake = FakeApi(web_origin=WEB_URL)
    fp = open_field(fake)
    page = fp.open()
    expect(_detail(page)).to_contain_text("CA #101")
    fp.context.set_offline(True)
    page.get_by_placeholder("Ghi nhận kết quả hiện trường...").fill("Ghi chú sau khi ca đã đóng")
    page.get_by_role("button", name="Lưu ghi chú").click()
    expect(page.get_by_role("status")).to_contain_text('"Ghi nhận kết quả" đã lưu trong máy')

    fake.respond[("POST", "/field/cases/101/events")] = (409, {"detail": "Ca đã đóng, không ghi thêm được"})
    fp.context.set_offline(False)
    review = page.get_by_role("region", name="Thao tác cần xem lại")
    expect(review).to_contain_text("1 thao tác chưa được máy chủ chấp nhận")
    expect(review).to_contain_text("Ghi nhận kết quả")
    expect(review).to_contain_text("Ghi chú sau khi ca đã đóng")
    expect(review).to_contain_text("Ca đã đóng, không ghi thêm được")

    page.once("dialog", lambda dialog: dialog.accept())
    review.get_by_role("button", name="Bỏ thao tác").click()
    expect(page.get_by_role("region", name="Thao tác cần xem lại")).to_have_count(0)
    assert len(fake.find("POST", "/field/cases/101/events")) == 1, "bỏ thao tác thì không gửi lại"


def test_offline_snapshot_is_shown_when_the_api_is_unreachable(open_field, expect):
    fake = FakeApi(web_origin=WEB_URL)
    fp = open_field(fake)
    page = fp.open()
    expect(_detail(page)).to_contain_text("CA #101")
    page.wait_for_timeout(500)  # bản lưu ghi vào IndexedDB sau khi tải xong

    fake.unreachable = True
    page.reload()
    expect(page.get_by_text("Đang xem bản lưu offline lúc")).to_be_visible()
    expect(_case_button(page, "Wi-Fi chập chờn")).to_be_visible()
    expect(_detail(page)).to_contain_text("CA #101")
    expect(page.locator("main [role=alert]")).to_have_count(0)


# ============================================================================ bố cục
@pytest.mark.parametrize("width,height", [(1440, 900), (375, 812)], ids=["wide", "phone"])
def test_layout_fits_wide_and_phone_screens(open_field, expect, width, height):
    fp = open_field(width=width, height=height)
    page = fp.open()
    expect(_detail(page)).to_contain_text("CA #101")
    page.wait_for_timeout(300)
    sizes = page.evaluate(
        """() => {
          const main = document.querySelector('main > *');
          return [document.documentElement.scrollWidth, document.documentElement.clientWidth,
                  main.scrollWidth, main.clientWidth];
        }"""
    )
    assert sizes[0] <= sizes[1] and sizes[2] <= sizes[3] + 1, f"tràn ngang: {sizes}"
    queue = page.locator("section").filter(has=page.get_by_role("heading", name="Hàng đợi ca sửa")).first
    list_box, detail_box = queue.bounding_box(), _detail(page).bounding_box()
    if width >= 1280:
        assert detail_box["x"] > list_box["x"] + list_box["width"] - 1, "màn rộng: danh sách và chi tiết cạnh nhau"
    else:
        assert detail_box["y"] >= list_box["y"] + list_box["height"] - 1, "điện thoại: chi tiết nằm dưới danh sách"
        assert detail_box["width"] <= width
    for name in ("Tạo ca sửa", "Tạo đội"):
        box = page.get_by_role("button", name=name).bounding_box()
        assert box and box["x"] >= 0 and box["x"] + box["width"] <= width + 1, name

    if SCREENSHOTS:
        out = Path(SCREENSHOTS)
        out.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(out / f"field-{width}-top.png"))
        # Trang cuộn bên trong <main>: nới khung nhìn bằng chiều cao nội dung để chụp trọn.
        full = page.evaluate("document.querySelector('main > *').scrollHeight")
        page.set_viewport_size({"width": width, "height": int(full) + 60})
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / f"field-{width}-full.png"))
