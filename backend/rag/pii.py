"""Che dữ liệu cá nhân trước khi gửi bối cảnh ca hiện trường tới LLM / dịch vụ embedding.

Kỹ thuật viên cần model thiết bị, triệu chứng và khu vực; mô hình AI không cần số nhà, số điện
thoại hay email của khách. Che bằng quy tắc (regex), không phải bộ nhận dạng tên riêng: TÊN người
viết tự do trong triệu chứng/câu hỏi vẫn có thể lọt qua — xem giới hạn trong docs/RAG-ROADMAP.md.
"""

from __future__ import annotations

import re
import unicodedata

PHONE_PLACEHOLDER = "[đã ẩn SĐT]"
EMAIL_PLACEHOLDER = "[đã ẩn email]"

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Số Việt Nam: 0xx… hoặc +84 / (84), có thể cách bằng dấu cách, chấm, gạch: 0912 345 678,
# +84 912.345.678, +84 (0) 912 345 678, (028) 3823 4567. Không chạm mã lỗi (E-204), IP, serial
# chữ+số, giờ (08:30).
_PHONE = re.compile(r"(?<![\w+])(?:\(?\+?84\)?[\s.\-]?(?:\(0\)[\s.\-]?)?|\(?0)\d{1,3}\)?(?:[\s.\-]?\d){6,9}(?!\w)")
# Ký tự toàn khổ (bàn phím IME): "０９１２…" → "0912…", "＠" → "@" để các mẫu trên nhận ra.
_FULLWIDTH_ASCII = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}


def mask_pii(text: str | None) -> str:
    text = (text or "").translate(_FULLWIDTH_ASCII)
    text = _EMAIL.sub(EMAIL_PLACEHOLDER, text)
    return _PHONE.sub(PHONE_PLACEHOLDER, text)


def strip_placeholders(text: str) -> str:
    """Bỏ nhãn "[đã ẩn …]" khi chấm độ liên quan (chúng không bao giờ có trong tài liệu)."""
    return text.replace(PHONE_PLACEHOLDER, " ").replace(EMAIL_PLACEHOLDER, " ")


def _fold(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn").lower()


# Cấp quận/huyện trở lên: đủ để chọn quy trình theo vùng, không xác định được hộ khách hàng.
_AREA_LEVEL = re.compile(
    r"^(?:quan|q\.|q\s*\d|huyen|h\.\s|thi xa|tx\.|thanh pho|tp\.|tp\s|tp$|tinh|district|province|city)", re.IGNORECASE
)


def coarse_area(address: str | None) -> str:
    """ "Số 12 ngõ 34 Nguyễn Trãi, P. Thanh Xuân Trung, Quận Thanh Xuân, Hà Nội" → "Quận Thanh Xuân, Hà Nội".

    Không nhận ra cấp hành chính nào thì chỉ giữ phần cuối (thường là tỉnh/thành) nếu nó không
    chứa số; địa chỉ một phần ("12 Nguyen Trai") bị ẩn hẳn.
    """
    parts = [part.strip() for part in re.split(r"[,;\n]+", address or "") if part.strip()]
    for index, part in enumerate(parts):
        if _AREA_LEVEL.match(_fold(part)):
            return ", ".join(parts[index:])
    if len(parts) >= 2 and not re.search(r"\d", parts[-1]):
        return parts[-1]
    return ""
