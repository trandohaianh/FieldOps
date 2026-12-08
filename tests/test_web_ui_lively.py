"""Giao diện web "sinh động" + tiêu đề dạng danh từ.

Hai nhóm kiểm thử:
- Kiểm tra mã nguồn (luôn chạy, kể cả trong CI): CSS tắt chuyển động khi người dùng chọn
  "giảm chuyển động", và các tiêu đề cũ dạng câu/động từ không còn trong giao diện.
- Kiểm tra trên trình duyệt thật (Playwright): chỉ chạy khi có web + API đang chạy và có tài
  khoản thử (FIELDOPS_UI_EMAIL / FIELDOPS_UI_PASSWORD); nếu không thì bỏ qua sạch sẽ.
  Đăng nhập đúng MỘT lần cho cả module (API giới hạn số lần đăng nhập).

Chạy trên máy: python -m pytest --noconftest tests/test_web_ui_lively.py
"""

from __future__ import annotations

import os
import re
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "frontend"
WEB_URL = os.getenv("FIELDOPS_WEB_URL", "http://localhost:3001").rstrip("/")
API_URL = os.getenv("FIELDOPS_API_URL", "http://localhost:8000").rstrip("/")

# Tiêu đề cũ (câu, câu hỏi, cụm động từ/mệnh lệnh, quá dài) -> tiêu đề mới dạng danh từ ngắn.
RENAMED_TITLES = {
    "Hỗ trợ xử lý ca tại hiện trường": "Ca sửa hiện trường",
    "Tạo ca sửa / bàn giao hiện trường": "Phiếu ca sửa mới",
    "Thêm kết nối": "Kết nối mới",
    "Bắt đầu hỏi đáp": "Hỏi đáp tài liệu",
    "Nhúng khung chat vào website": "Khung chat nhúng website",
    "Xác nhận vị trí khách": "Vị trí khách",
    "Xin chào! Tôi có thể giúp gì?": "Trợ lý tài liệu",
    "Một hệ thống, ba cách đưa AI đến với dữ liệu": "Ba cách dùng AI trên cùng dữ liệu",
    "Một vòng vận hành khép kín cho dịch vụ hiện trường": "Vòng vận hành khép kín",
    "Không chỉ là chatbot — là cả một pipeline dữ liệu có thể audit": "Pipeline dữ liệu có thể audit",
    "Con người kiểm soát": "Quyền quyết định của con người",
    "Mobile cho kỹ thuật viên": "Ứng dụng di động cho kỹ thuật viên",
    "Hỏi trực tiếp trong app": "Hỏi đáp trong ứng dụng",
    "Nhúng vào website khác": "Khung chat nhúng website",
    "Được đo kiểm thật, không phải con số quảng cáo": "Số liệu kiểm chứng được",
    "Xây dựng trên nền tảng công nghệ đã kiểm chứng": "Nền tảng công nghệ",
    "Xem trước — mỗi câu trả lời đều kèm bằng chứng": "Bằng chứng kèm từng câu trả lời",
}
# Câu cũ chuyển xuống đoạn mô tả ngay dưới tiêu đề mới (giữ ý), không còn là tiêu đề.
MOVED_TO_SUBTITLE = {
    "Dữ liệu của bạn, chỉ mình bạn thấy": "Kho dữ liệu riêng cho từng người dùng",
    "Sẵn sàng để tài liệu tự trả lời câu hỏi?": "Tài khoản dùng thử miễn phí",
    "Chọn một ca để xem chi tiết": "Chi tiết ca sửa",
    # "Sửa thông tin ca" vẫn là nhãn NÚT mở trình sửa (giữ nguyên), chỉ thôi làm tiêu đề.
    "Sửa thông tin ca": "Thông tin ca",
}
# Chữ cũ vẫn hợp lệ ở chỗ khác (link "Quên mật khẩu?", nút "Đặt lại mật khẩu") nên chỉ cấm trong <h1>.
RENAMED_H1 = {
    "Quên mật khẩu?": "Liên kết khôi phục mật khẩu",
    "Tạo tài khoản": "Tài khoản mới",
    "Đặt lại mật khẩu": "Khôi phục mật khẩu",
}
# Câu mở đầu trang giới thiệu chuyển xuống đoạn mô tả, tiêu đề chính thành cụm danh từ.
OLD_HERO = "đến xử lý hiện trường có bằng chứng."
NEW_HERO = "Nền tảng vận hành dịch vụ hiện trường"


def _ui_sources() -> str:
    files = [*WEB.glob("app/**/*.tsx"), *WEB.glob("components/**/*.tsx")]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


# --------------------------------------------------------------------------- mã nguồn


def test_reduced_motion_turns_off_every_animation_and_transition():
    css = (WEB / "app" / "globals.css").read_text(encoding="utf-8")
    block = re.search(r"@media \(prefers-reduced-motion: reduce\)\s*\{(.*?)\n\}", css, re.S)
    assert block, "globals.css phải có khối @media (prefers-reduced-motion: reduce)"
    body = block.group(1)
    assert "animation: none !important" in body
    assert "transition: none !important" in body
    assert re.search(r"\*,\s*\*::before,\s*\*::after", body), "phải áp cho mọi phần tử và ::before/::after"


def test_lively_keyframes_use_brand_tokens_not_new_palette():
    css = (WEB / "app" / "globals.css").read_text(encoding="utf-8")
    for name in ("fo-fade-up", "fo-shimmer"):
        assert f"@keyframes {name}" in css
    glow = re.search(r"\.fo-page-glow\s*\{(.*?)\}", css, re.S)
    assert glow and "radial-gradient" in glow.group(1) and "var(--" in glow.group(1)


def test_old_sentence_and_verb_titles_are_gone():
    src = _ui_sources()
    left = [old for old in RENAMED_TITLES if old in src]
    assert not left, f"Tiêu đề cũ còn trong giao diện: {left}"
    landing = (WEB / "app" / "page.tsx").read_text(encoding="utf-8")
    hero = landing.split("<h1", 1)[1].split("</h1>", 1)[0].split(">", 1)[1]
    hero_text = " ".join(re.sub(r"<[^>]+>|\{\" \"\}", " ", hero).split())
    assert hero_text == NEW_HERO and OLD_HERO in landing, "câu cũ chuyển xuống đoạn mô tả"
    left_h1 = [old for old in RENAMED_H1 if re.search(rf">\s*{re.escape(old)}\s*</h1>", src)]
    assert not left_h1, f"Tiêu đề trang cũ còn trong <h1>: {left_h1}"
    headings = [
        " ".join(re.sub(r"<[^>]+>", " ", h).split()) for _, h in re.findall(r"<h([1-6])[^>]*>(.*?)</h>", src, re.S)
    ]
    moved_left = [old for old in MOVED_TO_SUBTITLE if any(old in h for h in headings)]
    assert not moved_left, f"Câu cũ vẫn là tiêu đề: {moved_left}"
    new_titles = {*RENAMED_TITLES.values(), *RENAMED_H1.values(), *MOVED_TO_SUBTITLE.values()}
    missing = [new for new in new_titles if new not in src]
    assert not missing, f"Thiếu tiêu đề mới: {missing}"


# --------------------------------------------------------------------------- trình duyệt


def _reachable(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3):  # noqa: S310 - chỉ gọi máy cục bộ
            return True
    except Exception:
        return False


@pytest.fixture(scope="module")
def pw():
    sync_api = pytest.importorskip("playwright.sync_api")
    if not _reachable(WEB_URL + "/") or not _reachable(API_URL + "/health"):
        pytest.skip(f"Web ({WEB_URL}) hoặc API ({API_URL}) chưa chạy")
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def session_state(pw, tmp_path_factory):
    """Đăng nhập MỘT lần qua giao diện, lưu cookie/localStorage dùng lại cho cả module."""
    email, password = os.getenv("FIELDOPS_UI_EMAIL"), os.getenv("FIELDOPS_UI_PASSWORD")
    if not email or not password:
        pytest.skip("Chưa đặt FIELDOPS_UI_EMAIL / FIELDOPS_UI_PASSWORD")
    ctx = pw.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    page.goto(WEB_URL + "/login")
    page.wait_for_load_state("networkidle")  # chờ hydrate, tránh form gửi kiểu HTML thuần
    page.fill("input[type=email]", email)
    page.fill("input[type=password]", password)
    page.click("button[type=submit]")
    page.wait_for_function("location.pathname.startsWith('/chat') || location.pathname.startsWith('/field')")
    headers = {"X-Requested-With": "fieldops", "X-Auth-Mode": "cookie"}
    # Đội + một ca để các thẻ số có giá trị khác 0 (thành viên >= 1, ca đang hoạt động >= 1).
    workspaces = ctx.request.get(API_URL + "/field/workspaces", headers=headers).json()
    if not workspaces:
        ws = ctx.request.post(API_URL + "/field/workspaces", data={"name": "Đội thử UI"}, headers=headers).json()
        ctx.request.post(
            API_URL + f"/field/workspaces/{ws['id']}/cases",
            data={"title": "Mất kết nối Internet", "symptom": "Đèn PON nháy đỏ"},
            headers=headers,
        )
    path = tmp_path_factory.mktemp("ui") / "state.json"
    ctx.storage_state(path=str(path))
    ctx.close()
    return str(path)


def _page(pw, state, *, width=1440, height=900, reduced=False):
    ctx = pw.new_context(
        storage_state=state,
        viewport={"width": width, "height": height},
        reduced_motion="reduce" if reduced else "no-preference",
    )
    return ctx, ctx.new_page()


# Ghi lại chữ số ĐẦU TIÊN mỗi thẻ hiển thị, để biết số có đếm lên từ 0 hay không.
FIRST_SEEN = """
window.__firstStat = {};
new MutationObserver(() => {
  document.querySelectorAll('[data-stat-value]').forEach((el) => {
    const key = el.closest('[data-stat-card]')?.getAttribute('data-label');
    if (key && !(key in window.__firstStat)) window.__firstStat[key] = el.textContent;
  });
}).observe(document, { subtree: true, childList: true, characterData: true });
"""


def _stat_values(page):
    return page.eval_on_selector_all(
        "[data-stat-card]",
        "els => Object.fromEntries(els.map(e => [e.dataset.label, e.querySelector('[data-stat-value]').textContent]))",
    )


def test_stat_cards_have_tone_icon_and_gradient_bar(pw, session_state):
    ctx, page = _page(pw, session_state)
    page.goto(WEB_URL + "/field")
    page.wait_for_selector("[data-stat-card]")
    cards = page.query_selector_all("[data-stat-card]")
    assert len(cards) >= 4
    tones = [c.get_attribute("data-tone") for c in cards]
    assert set(tones) <= {"problem", "ok", "attention", "brand", "brand-2", "brand-3"}
    assert "ok" in tones and "attention" in tones, "trạng thái giữ nghĩa: hoàn tất = ok, chờ = attention"
    for card in cards:
        assert card.query_selector("[data-stat-icon] svg"), "mỗi thẻ có chip biểu tượng"
        bar = card.query_selector("[data-stat-bar]")
        assert bar and "linear-gradient" in bar.evaluate("e => getComputedStyle(e).backgroundImage")
    ctx.close()


def test_numbers_count_up_to_the_same_value_as_reduced_motion(pw, session_state):
    ctx, page = _page(pw, session_state)
    page.add_init_script(FIRST_SEEN)
    page.goto(WEB_URL + "/field")
    page.wait_for_selector("[data-stat-card]")
    page.wait_for_timeout(1600)
    animated = _stat_values(page)
    first = page.evaluate("window.__firstStat")
    ctx.close()

    ctx, page = _page(pw, session_state, reduced=True)
    page.add_init_script(FIRST_SEEN)
    page.goto(WEB_URL + "/field")
    page.wait_for_selector("[data-stat-card]")
    page.wait_for_timeout(300)
    still = _stat_values(page)
    first_reduced = page.evaluate("window.__firstStat")
    ctx.close()

    assert animated == still, "đếm xong phải ra đúng số như khi tắt chuyển động"
    members = "Thành viên đội"
    assert int(animated[members]) >= 1
    assert first[members] == "0", "có chuyển động: số bắt đầu đếm từ 0"
    assert first_reduced[members] == animated[members], "giảm chuyển động: hiện ngay số cuối"


def test_sections_fade_up_and_stop_under_reduced_motion(pw, session_state):
    for reduced, expected in ((False, "fo-fade-up"), (True, "none")):
        ctx, page = _page(pw, session_state, reduced=reduced)
        page.goto(WEB_URL + "/field")
        page.wait_for_selector("[data-stat-card]")
        names = page.eval_on_selector_all(".fo-fade-up", "els => els.map(e => getComputedStyle(e).animationName)")
        assert len(names) >= 3
        assert set(names) == {expected}
        hover = page.eval_on_selector(
            "[data-stat-card]", "e => getComputedStyle(e).transitionDuration.split(',').map(parseFloat)"
        )
        assert (max(hover) > 0) is (not reduced)
        ctx.close()


def test_active_nav_item_and_page_title_use_brand_gradient(pw, session_state):
    ctx, page = _page(pw, session_state)
    page.goto(WEB_URL + "/field/schedule")
    active = page.wait_for_selector("nav a[aria-current=page]")
    assert active.inner_text().strip() == "Điều phối tuyến"
    assert "linear-gradient" in active.evaluate("e => getComputedStyle(e).backgroundImage")
    title_bar = page.eval_on_selector("h1", "e => getComputedStyle(e, '::before').backgroundImage")
    assert "linear-gradient" in title_bar
    glow = page.eval_on_selector(".fo-page-glow", "e => getComputedStyle(e).backgroundImage")
    assert "radial-gradient" in glow
    ctx.close()


def test_empty_state_has_illustration(pw, session_state):
    ctx, page = _page(pw, session_state)
    page.goto(WEB_URL + "/field/schedule")
    empty = page.wait_for_selector("[data-empty-state]")
    assert empty.query_selector("svg"), "trạng thái trống có hình minh hoạ"
    assert "Chưa có lịch cho ngày này" in empty.inner_text()
    ctx.close()


def test_skeleton_shows_while_api_is_held(pw, session_state):
    ctx, page = _page(pw, session_state)
    held = []
    page.route("**/analytics/overview*", lambda route: held.append(route))
    page.goto(WEB_URL + "/analytics")
    skeleton = page.wait_for_selector("[data-skeleton]")
    assert skeleton.get_attribute("role") == "status"
    assert skeleton.get_attribute("aria-label")
    assert page.query_selector_all("[data-skeleton] .fo-skeleton"), "khối xương có hình dạng trang"
    assert not page.query_selector("[data-stat-card]")
    for route in held:
        route.continue_()
    page.unroute("**/analytics/overview*")
    page.wait_for_selector("[data-stat-card]")
    assert not page.query_selector("[data-skeleton]")
    ctx.close()


@pytest.mark.parametrize("path", ["/field", "/field/schedule", "/analytics", "/settings", "/docs", "/admin"])
def test_no_horizontal_overflow_on_phone(pw, session_state, path):
    ctx, page = _page(pw, session_state, width=375, height=812)
    page.goto(WEB_URL + path)
    page.wait_for_selector("main > *")
    page.wait_for_timeout(1200)
    widths = page.evaluate(
        """() => {
          const el = document.querySelector('main > *');
          return [document.documentElement.scrollWidth, document.documentElement.clientWidth,
                  el.scrollWidth, el.clientWidth];
        }"""
    )
    assert widths[0] <= widths[1] and widths[2] <= widths[3] + 1, widths
    ctx.close()


def test_landing_page_titles_and_phone_layout(pw):
    ctx = pw.new_context(viewport={"width": 375, "height": 812})
    page = ctx.new_page()
    page.goto(WEB_URL + "/")
    page.wait_for_selector("h1")
    assert page.inner_text("h1").replace("\n", " ").strip() == NEW_HERO
    text = page.inner_text("body")
    assert not [old for old in RENAMED_TITLES if old in text]
    assert len(page.query_selector_all(".fo-fade-up")) >= 3
    sw, cw = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    assert sw <= cw
    ctx.close()
