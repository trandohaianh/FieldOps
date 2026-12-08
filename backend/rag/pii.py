"""Che dữ liệu cá nhân trước khi gửi bối cảnh ca hiện trường tới LLM / dịch vụ embedding.

Kỹ thuật viên cần model thiết bị, triệu chứng và khu vực; mô hình AI không cần số nhà, số điện
thoại, email hay biển số xe của khách. Che bằng quy tắc (regex), không phải bộ nhận dạng tên riêng:
TÊN người, tên đường đi kèm số nhà, hay cách viết địa chỉ chưa có trong mẫu vẫn có thể lọt qua — xem
giới hạn trong docs/RAG-ROADMAP.md.
"""

from __future__ import annotations

import re
import unicodedata

PHONE_PLACEHOLDER = "[đã ẩn SĐT]"
EMAIL_PLACEHOLDER = "[đã ẩn email]"
PLATE_PLACEHOLDER = "[đã ẩn biển số]"
ADDRESS_PLACEHOLDER = "[đã ẩn địa chỉ]"
_PLACEHOLDERS = (PHONE_PLACEHOLDER, EMAIL_PLACEHOLDER, PLATE_PLACEHOLDER, ADDRESS_PLACEHOLDER)

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Email viết tránh trong ngoặc: "khach [at] example [dot] com", "a (at) b.vn". Không xét "at" trần
# (tiếng Anh thường) để "08:30 at site" không bị che.
_EMAIL_SPELLED = re.compile(
    r"[\w.+-]+\s*[\[({]\s*(?:at|@|a\s*còng|a\s*cong)\s*[\])}]\s*[\w-]+"
    r"(?:\s*(?:[\[({]\s*(?:dot|chấm|cham|\.)\s*[\])}]|\.)\s*[\w-]+)+",
    re.IGNORECASE,
)
# Số Việt Nam: 0xx… hoặc +84 / (84), có thể cách bằng dấu cách, chấm, gạch: 0912 345 678,
# +84 912.345.678, +84 (0) 912 345 678, (028) 3823 4567. Không chạm mã lỗi (E-204), IP, serial
# chữ+số, giờ (08:30). Số dính liền chữ chỉ bị che khi chữ đó là nhãn số điện thoại ("sdt0912…"):
# mã hợp đồng/serial kiểu "HD0912345678" giữ nguyên.
_PHONE = re.compile(
    r"(?:(?<![\w+])|(?<=\bsdt)|(?<=\bsđt)|(?<=\bdt)|(?<=\bđt)|(?<=\btel)|(?<=\bphone)|(?<=\bmobile)|(?<=\bhotline)"
    r"|(?<=\bzalo))"
    r"(?:\(?\+?84\)?[\s.\-]?(?:\(0\)[\s.\-]?)?|\(?0)\d{1,3}\)?(?:[\s.\-]?\d){6,9}(?!\w)",
    re.IGNORECASE,
)
# Biển số xe (dữ liệu cá nhân theo NĐ 13/2023): dạng có dấu chấm "29A-123.45" ở bất kỳ đâu; dạng 4 số
# "30E-1234" chỉ khi có nhãn "biển số"/"BKS" (dạng trần dễ trùng mã cáp kiểu "12FO-1234").
_PLATE = re.compile(r"(?<![\w.])\d{2}[A-Z]{1,2}\d?-?\s?\d{3}\.\d{2}(?![\w.])")
_PLATE_LABELLED = re.compile(
    r"(\b(?:biển\s+số|biển\s+kiểm\s+soát|bks|bien\s+so)(?:\s+xe)?\s*[:\-]?\s*)\d{2}[a-z]{1,2}\d?[-\s.]?\d{3,5}(?:\.\d{2})?(?![\w.])",
    re.IGNORECASE,
)
# Số nhà, ngõ/ngách/hẻm… viết tự do trong triệu chứng/câu hỏi. Không xét "số" trần ("cột điện số
# 0123/45") hay "ngõ ra" (cổng ra của splitter).
_ADDRESS_PART = (
    r"(?:nhà\s+số|số\s+nhà|nha\s+so|so\s+nha|ngõ|ngo|ngách|ngach|hẻm|kiệt|kiet|khu\s+phố|thôn|thon|xóm|xom|ấp)"
    r"\s+\d+[a-z]?(?:/\d+[a-z]?)*(?!\w)"
)
_HOUSE_ADDRESS = re.compile(rf"\b{_ADDRESS_PART}(?:[\s,]+{_ADDRESS_PART})*", re.IGNORECASE)
# Ký tự toàn khổ (bàn phím IME): "０９１２…" → "0912…", "＠" → "@" để các mẫu trên nhận ra.
_FULLWIDTH_ASCII = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}


def mask_pii(text: str | None) -> str:
    text = (text or "").translate(_FULLWIDTH_ASCII)
    text = _EMAIL.sub(EMAIL_PLACEHOLDER, text)
    text = _EMAIL_SPELLED.sub(EMAIL_PLACEHOLDER, text)
    text = _PLATE_LABELLED.sub(lambda match: match.group(1) + PLATE_PLACEHOLDER, text)
    text = _PLATE.sub(PLATE_PLACEHOLDER, text)
    text = _HOUSE_ADDRESS.sub(ADDRESS_PLACEHOLDER, text)
    return _PHONE.sub(PHONE_PLACEHOLDER, text)


def strip_placeholders(text: str) -> str:
    """Bỏ nhãn "[đã ẩn …]" khi chấm độ liên quan (chúng không bao giờ có trong tài liệu)."""
    for placeholder in _PLACEHOLDERS:
        text = text.replace(placeholder, " ")
    return text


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
