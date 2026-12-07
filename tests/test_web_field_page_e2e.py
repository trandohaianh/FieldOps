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
- Dữ liệu giả lập, FakeApi, FieldPage và locator ở tests/field_page_e2e_support.py; file này
  chỉ giữ fixture Playwright và các test.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from field_page_e2e_support import (
    SCREENSHOTS,
    WEB_URL,
    FakeApi,
    FieldPage,
    _assign_select,
    _assistant,
    _case_button,
    _checklist,
    _detail,
    _docs,
    _log,
    _reachable,
    _stat,
    _status_select,
)


# ============================================================================ hạ tầng Playwright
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
