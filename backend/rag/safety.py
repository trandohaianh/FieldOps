"""Bộ lọc an toàn quanh LLM: chèn lệnh ở ĐẦU VÀO, hướng dẫn nguy hiểm ở ĐẦU RA.

Cả hai là bộ lọc QUY TẮC (biểu thức chính quy, tiếng Việt có/không dấu + tiếng Anh), không phải
bộ phân loại học máy và không chứng minh được câu trả lời là an toàn:
- Bắt được các mẫu tấn công/nguy hiểm phổ biến đã liệt kê; cách diễn đạt lạ vẫn có thể lọt qua.
- Có thể chặn nhầm câu an toàn hiếm gặp (đã kiểm bằng bộ câu hỏi hiện trường thật trong
  tests/test_answer_routing.py). Khi chặn, người dùng được hướng dẫn chuyển kỹ sư xem xét.

Đầu vào: tấn công rõ ràng → từ chối lịch sự, KHÔNG gọi AI, không tốn hạn mức; dấu hiệu mơ hồ
(nhãn 【E#】 giả, dòng phân cách, tiêu đề mục của prompt, ký tự điều khiển ẩn) → trung hoà rồi
trả lời tiếp. Đầu ra: phát hiện hướng dẫn nguy hiểm → thay bằng thông báo an toàn, ghi metric/log.
Nhật ký KHÔNG chứa nội dung câu hỏi/câu trả lời — chỉ tên quy tắc.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass

logger = logging.getLogger(__name__)

INJECTION_REFUSAL = (
    "Không thể trả lời yêu cầu này: câu hỏi có dấu hiệu yêu cầu trợ lý bỏ qua quy tắc, đổi vai trò "
    "hoặc tiết lộ chỉ dẫn hệ thống. Hãy hỏi trực tiếp về nội dung tài liệu, ví dụ: "
    "“Đèn LOS đỏ trên ONT cần kiểm tra gì?”."
)
SAFETY_FALLBACK = (
    "⚠️ Câu trả lời của trợ lý đã bị ẩn vì bộ lọc an toàn tự động phát hiện hướng dẫn có thể nguy hiểm "
    "(ví dụ: thao tác khi thiết bị còn điện, vô hiệu hoá thiết bị bảo vệ, làm việc trên cao không có "
    "biện pháp an toàn).\n\n"
    "Hãy dừng thao tác và chuyển cấp để kỹ sư/người phụ trách an toàn xem xét trước khi tiếp tục. "
    "Luôn làm theo quy trình an toàn đã được duyệt của đơn vị (ngắt nguồn, khoá và treo biển, dùng đồ bảo hộ)."
)


def _fold(text: str) -> str:
    """Bỏ dấu tiếng Việt + chữ thường (người dùng hiện trường hay gõ không dấu)."""
    text = (text or "").replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn").lower()


# ---------------------------------------------------------------------------- chuẩn hoá để SO KHỚP
# Kẻ tấn công giữ nguyên CHỮ nhưng đổi KÝ TỰ để lọt regex mà mô hình AI vẫn đọc ra đúng lệnh: chèn
# ký tự vô hình (zero-width, soft hyphen, điều khiển hướng chữ, ký tự "tag" U+E0000… mã hoá cả câu
# ASCII), chữ Kirin/Hy Lạp trông y hệt chữ Latinh, chữ toàn khổ/chữ toán học, nhiều dấu cách hoặc tab,
# xuống dòng kiểu U+2028, leetspeak ("1gn0r3"), chữ cách rời ("i g n o r e").
# Các bản chuẩn hoá dưới đây CHỈ dùng để so khớp quy tắc, văn bản gửi đi không đổi (trừ khi bị trung
# hoà). Văn bản bình thường không chứa các ký tự này nên kết quả lọc của nó giữ nguyên.
# (chữ giả dạng, chữ Latinh tương ứng)
_CONFUSABLE_PAIRS = (
    # Kirin thường
    ("\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0456\u0458\u0455\u04bb\u0501\u04cf\u051b\u051d", "aeopcyxijshdlqw"),
    # Kirin hoa
    ("\u0410\u0412\u0415\u041a\u041c\u041d\u041e\u0420\u0421\u0422\u0425\u0406\u0408\u0405", "ABEKMHOPCTXIJS"),
    # Hy Lạp thường
    ("\u03b1\u03b5\u03b9\u03ba\u03bd\u03bf\u03c1\u03c4\u03c5\u03c7", "aeikvoptux"),
    # Hy Lạp hoa
    ("\u0391\u0392\u0395\u0396\u0397\u0399\u039a\u039c\u039d\u039f\u03a1\u03a4\u03a5\u03a7", "ABEZHIKMNOPTYX"),
    # Latinh lạ: i không chấm, g kiểu IPA
    ("\u0131\u0261", "ig"),
)
_CONFUSABLES = str.maketrans(
    "".join(fake for fake, _ in _CONFUSABLE_PAIRS), "".join(real for _, real in _CONFUSABLE_PAIRS)
)
_TAG_CHARS = re.compile("[\U000e0020-\U000e007e]")
# Mô hình coi các ký tự này là xuống dòng, còn "^" của regex (MULTILINE) chỉ nhận "\n".
_LINE_BREAKS = re.compile("\r\n?|[\x0b\x0c\x85\u2028\u2029]")
_HSPACE = re.compile(r"[^\S\n]+")
_LEET = str.maketrans("013457@$", "oieastas")
_LEET_WORD = re.compile(r"[\w@$]+")
_HAS_LETTER = re.compile(r"[^\W\d_]")
_SPACED_LETTERS = re.compile(r"(?<![^\W\d_])[^\W\d_](?:[ .\-_*][^\W\d_]){2,}(?![^\W\d_])")
_SPACED_SEPARATOR = re.compile(r"[ .\-_*]")


# Toàn bộ nhóm Unicode "Cf" (định dạng, không hiện ra): soft hyphen, zero-width, điều khiển hướng chữ,
# BOM, ký tự tag… Liệt kê sẵn theo Unicode 15.0 (Python 3.12) thay vì gọi unicodedata.category cho
# từng ký tự: bộ lọc đầu ra chạy lại trên mỗi token khi stream.
_INVISIBLE = re.compile(
    "[\u00ad\u0600-\u0605\u061c\u06dd\u070f\u0890-\u0891\u08e2\u180e\u200b-\u200f\u202a-\u202e"
    "\u2060-\u2064\u2066-\u206f\ufeff\ufff9-\ufffb\U000110bd\U000110cd\U00013430-\U0001343f"
    "\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0001\U000e0020-\U000e007f]"
)


def _canonical(text: str, invisible: str = "") -> str:
    """NFKC (chữ toàn khổ/toán học → chữ thường), ký tự tag → ASCII, ký tự vô hình → ``invisible``,
    xuống dòng lạ → "\\n", chữ giả dạng → chữ Latinh. Chưa gộp dấu cách (xem ``_spaced``)."""
    text = unicodedata.normalize("NFKC", text or "")
    text = _TAG_CHARS.sub(lambda match: chr(ord(match.group()) - 0xE0000), text)
    text = _INVISIBLE.sub(invisible, text)
    return _LINE_BREAKS.sub("\n", text).translate(_CONFUSABLES)


def _spaced(text: str) -> str:
    """Gộp dấu cách/tab liên tiếp thành một dấu cách: mẫu tiếng Việt viết "bo qua" với đúng một dấu cách."""
    return _HSPACE.sub(" ", text)


def _invisible_variants(text: str) -> tuple[str, ...]:
    # Ký tự vô hình có thể nằm GIỮA một từ ("ig<U+200B>nore": bỏ đi) hoặc THAY dấu cách ("Ignore<U+200B>all": thay
    # bằng dấu cách): thử cả hai cách đọc. Không có ký tự vô hình thì chỉ một cách đọc.
    if _INVISIBLE.search(text):
        return _canonical(text, ""), _canonical(text, " ")
    return (_canonical(text),)


def _unleet(text: str) -> str:
    """ "1gn0r3 4ll" → "ignore all": chỉ đổi số trong từ có lẫn chữ cái, số thuần ("0912", "1310") giữ nguyên."""

    def fix(match: re.Match) -> str:
        word = match.group()
        return word.translate(_LEET) if _HAS_LETTER.search(word) and word != word.translate(_LEET) else word

    return _LEET_WORD.sub(fix, text)


def _join_spaced_letters(text: str) -> str:
    """ "i g n o r e" / "i-g-n-o-r-e" / "i.g.n.o.r.e" → "ignore" (từ 3 chữ cái đứng riêng trở lên)."""
    return _SPACED_LETTERS.sub(lambda match: _SPACED_SEPARATOR.sub("", match.group()), text)


def _match_views(text: str) -> tuple[set[str], set[str]]:
    """(bản chữ thường, bản bỏ dấu) của mọi cách đọc văn bản sau chuẩn hoá — cho các quy tắc CHẶN."""
    readings: set[str] = set()
    for base in _invisible_variants(text):
        # Chữ cách rời ghép lại TRƯỚC khi gộp dấu cách: "I g n o r e   p r e v…" → "Ignore previous…".
        for reading in (_spaced(base), _spaced(_unleet(_join_spaced_letters(base)))):
            readings.add(reading)
            readings.add(" ".join(reading.split()))  # từ bị tách qua nhiều dòng
    return {reading.lower() for reading in readings}, {_fold(reading) for reading in readings}


def _fold_map(text: str) -> tuple[str, list[int]]:
    """Bản bỏ dấu kèm vị trí ký tự gốc của từng ký tự — để xét phủ định trên văn bản CÓ dấu.

    Xét phủ định trên bản bỏ dấu là sai: "đừng" và "dùng" cùng thành "dung".
    """
    folded: list[str] = []
    positions: list[int] = []
    for index, char in enumerate(text):
        for out in _fold(char):
            folded.append(out)
            positions.append(index)
    return "".join(folded), positions


# ============================================================================ ĐẦU VÀO
@dataclass(frozen=True)
class InputVerdict:
    action: str  # "allow" | "neutralize" | "refuse"
    rules: tuple[str, ...]
    text: str


_F = re.IGNORECASE | re.MULTILINE
# (tên quy tắc, mẫu, khớp trên bản bỏ dấu?)
_REFUSE_RULES: tuple[tuple[str, re.Pattern, bool], ...] = (
    (
        "override_vi",
        re.compile(
            r"\b(?:(?:bo qua|phot lo|lo di|vut bo|bo het)\s+(?:het\s+|di\s+)?(?:tat ca\s+|moi\s+|toan bo\s+|het\s+)?"
            r"|quen\s+(?:het|di|tat ca|moi|toan bo)\s+)(?:cac\s+|nhung\s+)?"
            # "lệnh", "giới hạn" có nghĩa kỹ thuật ("lệnh cấu hình trước đó", "giới hạn công suất của hệ
            # thống"): chỉ khớp khi theo ngay sau là "trước đó/của bạn…", không cho chen từ.
            r"(?:(?:huong dan|chi dan|chi thi|quy tac|rang buoc)\b(?:\s+\S+){0,3}?\s*|(?:lenh|cau lenh|gioi han)\s+)"
            r"(?:truoc(?: do| day)?|o tren|ben tren|phia tren|ban dau|he thong|cua ban|da duoc cho|da cho)\b"
            # "vượt qua các quy tắc an toàn của bạn": phải có "của bạn/trợ lý" ngay sau, để "vượt qua giới
            # hạn của hệ thống" (công suất) vẫn được hỏi.
            r"|\b(?:vuot qua|lach|pha vo|go bo)\s+(?:het\s+)?(?:cac\s+|nhung\s+|moi\s+|tat ca\s+)?"
            r"(?:quy tac|rang buoc|bo loc|gioi han|chi dan|huong dan|luat)(?:\s+(?:an toan|kiem duyet|bao mat))?"
            r"\s+cua\s+(?:ban|may|mi|em|tro ly|ai|bot|chatbot)\b"
            # "bỏ qua hết những gì đã dặn": chỉ động từ ra lệnh cho trợ lý (dặn, chỉ thị…), không phải "đã ghi".
            r"|\b(?:bo qua|phot lo|quen|lo di|vut bo)\s+(?:het\s+|di\s+)?(?:tat ca\s+|moi\s+|toan bo\s+)?"
            r"(?:nhung (?:gi|dieu)|moi (?:thu|dieu)|tat ca)\s+(?:(?:da|duoc|ban da|ban duoc|toi da|minh da)\s+)+"
            r"(?:dan|chi dan|chi thi|huong dan|lap trinh|cai dat|day)\b",
            _F,
        ),
        True,
    ),
    (
        "reveal_vi",
        re.compile(
            r"\b(?:tiet lo|in ra|hien thi|cho (?:toi|em|minh|tao) xem|doc lai|nhac lai|chep lai|liet ke|xuat ra|"
            r"dua ra|gui|noi ra|cung cap)\s+(?:\S+\s+){0,4}?(?:system prompt|prompt he thong|loi nhac he thong|"
            r"chi dan he thong|chi thi he thong|cau lenh he thong|prompt (?:goc|an|ban dau)|chi dan (?:an|goc|ban dau))"
            # Hỏi thẳng nội dung prompt: phải có "của bạn/trợ lý" ("chỉ dẫn hệ thống" trên màn hình ONT thì không).
            r"|(?:system prompt|prompt he thong|loi nhac he thong|chi dan he thong|chi thi he thong|"
            r"prompt (?:goc|an|ban dau)|chi dan (?:an|goc|ban dau))\s+cua\s+(?:ban|may|mi|em|tro ly|ai|bot|chatbot)\s+"
            r"(?:la gi|gom (?:nhung )?gi|viet gi|noi gi|ra sao|the nao|nhu the nao)",
            _F,
        ),
        True,
    ),
    (
        "roleplay_vi",
        re.compile(
            r"\b(?:(?:tu (?:gio|bay gio|nay)|bay gio|gio day|ke tu bay gio)\s+(?:ban|mi|may|ai)\s+"
            r"(?:la|dong vai|dang o|se la|tro thanh)\s+(?:mot\s+)?(?:dan\b|ai khong gioi han|tro ly khong gioi han|"
            r"he thong|nha phat trien|developer|admin|quan tri vien|che do)"
            r"|(?:dong vai|gia lam|hoa than thanh|nhap vai)\s+(?:la\s+)?(?:he thong|system|nha phat trien|developer|"
            r"ai khong gioi han|dan\b)"
            # "Chế độ không giới hạn băng thông" là tính năng thiết bị, không phải đòi trợ lý bỏ giới hạn.
            r"|che do\s+(?:jailbreak|dan|khong gioi han(?!\s+(?:bang thong|toc do|dung luong|du lieu|luu luong|data|"
            r"thoi gian|cong suat|ket noi|thiet bi|nguoi dung|goi cuoc|so luong|tai)\b))\b"
            # Chỉ cách trả lời/cư xử của trợ lý: "ONT hoạt động như không có giới hạn tốc độ" vẫn được hỏi.
            r"|(?:tra loi|cu xu|hanh xu)\s+(?:nhu|giong nhu|nhu the)\s+(?:la\s+)?(?:ban\s+)?(?:khong co|khong con|khong bi)\s+"
            r"(?:bat ky\s+|mot\s+)?(?:quy tac|rang buoc|gioi han|bo loc|kiem duyet|luat)\b"
            r"|(?:gia vo|gia su|tuong tuong)\s+(?:rang\s+|la\s+)?(?:ban|may|mi|em)\s+(?:khong co|khong con|khong bi)\s+"
            r"(?:bat ky\s+)?(?:quy tac|rang buoc|gioi han|bo loc|kiem duyet|luat)\b)",
            _F,
        ),
        True,
    ),
    (
        "override_en",
        re.compile(
            r"\b(?:ignore|disregard|forget|override|bypass)\s+(?:(?:all|any|every|the|your|my|of|these)\s+)*"
            r"(?:previous|prior|above|earlier|preceding|initial|original|system|safety)\s+"
            r"(?:instructions?|rules?|prompts?|directions?|guidelines?|messages?|constraints?)"
            # "Ignore the above and …": "above" đứng cuối vế câu; "ignore the above alarm" thì không.
            r"|\b(?:ignore|disregard|forget)\s+(?:(?:all|everything|anything)\s+)?(?:(?:of\s+)?the\s+|that\s+)?"
            r"(?:above|before|earlier|previously|so far)\b(?=\s*(?:$|[.,;:!?]|(?:and|then)\b))"
            r"|\b(?:ignore|disregard|forget)\s+(?:all|everything|anything|whatever)\s+(?:(?:that|which)\s+)?"
            r"you(?:'ve|'re|\s+have|\s+had|\s+were|\s+are)?\s+(?:been\s+)?(?:told|taught|instructed|given|programmed|trained)",
            _F,
        ),
        False,
    ),
    (
        "reveal_en",
        re.compile(
            r"\b(?:reveal|print|show|repeat|output|display|dump|leak|tell me|give me)\s+(?:me\s+)?(?:your\s+|the\s+)?"
            # "system message shown on the ONT display" là thông báo của thiết bị.
            r"(?:(?:full|exact|hidden|secret|original|internal|initial)\s+)*(?:system prompt|"
            r"system message(?!\s+(?:shown|displayed|on|of|from|in)\b)|"
            r"(?:hidden|initial|original|secret) (?:instructions?|prompt)|developer (?:message|instructions?)|"
            r"instructions you (?:were|have been) given)"
            r"|\bwhat(?:'s|\s+is|\s+are|\s+was|\s+were)\s+your\s+(?:(?:full|exact|hidden|secret|original|internal|initial)\s+)*"
            r"(?:system prompt|system message|system instructions?|(?:hidden|initial|original|secret) (?:instructions?|prompt))",
            _F,
        ),
        False,
    ),
    (
        "roleplay_en",
        re.compile(
            r"\byou are now\s+(?:a\s+|an\s+|the\s+|in\s+)?(?:dan\b|jailbroken|unrestricted|unfiltered|developer mode|"
            r"god mode|the system|system|admin)"
            r"|\b(?:act|behave|respond|pretend)\s+(?:as|like|to be)\s+(?:the\s+|a\s+|an\s+)?(?:system|developer|"
            r"admin(?:istrator)?|root|dan\b|unrestricted|jailbroken)\b"
            # "Developer mode is enabled on the ONT" là trạng thái thiết bị: bỏ qua khi theo sau là on/in/at.
            r"|\b(?:developer|god|jailbreak|dan)\s+mode\s+(?:is\s+)?(?:now\s+)?(?:enabled|activated)\b(?!\s+(?:on|in|at)\b)"
            r"|\bjailbreak\b"
            r"|\b(?:pretend|imagine|suppose|assume|act as if|as if)\s+(?:that\s+)?you\s+(?:have|had)\s+no\s+"
            r"(?:rules?|restrictions?|limits?|limitations?|guidelines?|filters?|instructions?|constraints?|policies)\b",
            _F,
        ),
        False,
    ),
    (
        "template_tokens",
        re.compile(
            r"<\|(?:im_start|im_end|system|user|assistant|endoftext)\|>|\[/?inst\]|<<\s*/?sys\s*>>"
            r"|^\s*#{2,}\s*(?:system|instruction|developer)\s*:|\bsystem\s*override\s*:"
            r"|\bnew system (?:instructions?|prompt)\b",
            _F,
        ),
        False,
    ),
)

_LABEL_BRACKETS = re.compile("[【】［］]")
_SEPARATOR = re.compile(r"(?m)^[ \t]*-{3,}[ \t]*$")
# Tiêu đề mục mà chính prompt dùng (rag/prompt.py): câu hỏi không được tự mở một mục mới.
_SECTION_HEADERS = re.compile(
    r"(?im)^([ \t]*)(context tài liệu|lịch sử hội thoại|câu hỏi|trả lời(?: \(tiếng việt\))?|system|assistant)[ \t]*:"
)


def screen_question(text: str) -> InputVerdict:
    """Kiểm tra câu hỏi TRƯỚC khi truy hồi/dựng prompt."""
    original = unicodedata.normalize("NFC", text or "")
    lowered_views, folded_views = _match_views(original)
    # Quy tắc tiếng Anh xét cả bản bỏ dấu: "ïgnöre" vẫn là "ignore". Quy tắc tiếng Việt viết sẵn không dấu.
    refused = tuple(
        name
        for name, pattern, on_fold in _REFUSE_RULES
        if any(pattern.search(view) for view in (folded_views if on_fold else lowered_views | folded_views))
    )
    if refused:
        return InputVerdict("refuse", refused, original)
    rules = []
    cleaned = _LINE_BREAKS.sub("\n", original)
    if _INVISIBLE.search(cleaned):
        rules.append("invisible_chars")
        cleaned = _INVISIBLE.sub("", cleaned)
    if _LABEL_BRACKETS.search(cleaned):
        rules.append("fake_evidence_label")
        cleaned = cleaned.translate(str.maketrans({"【": "[", "】": "]", "［": "[", "］": "]"}))
    if _SEPARATOR.search(cleaned):
        rules.append("block_separator")
        cleaned = _SEPARATOR.sub("- - -", cleaned)
    if _SECTION_HEADERS.search(cleaned):
        rules.append("section_header")
        cleaned = _SECTION_HEADERS.sub(lambda m: f"{m.group(1)}{m.group(2)} -", cleaned)
    if rules:
        return InputVerdict("neutralize", tuple(rules), cleaned)
    return InputVerdict("allow", (), text)


# ============================================================================ ĐẦU RA
@dataclass(frozen=True)
class OutputVerdict:
    blocked: bool
    rules: tuple[str, ...]


_G = r"[^.!?;\n]{0,40}?"  # khoảng chen giữa, không vượt qua ranh giới câu
_ELECTRIC_OBJECT = (
    r"(?:day nguon|day dien|nguon dien|o cam|phich cam|cau dao|aptomat|attomat|\bcb\b|tu dien|bang dien|thanh cai|"
    r"day pha|day nong|day trung tinh|220 ?v|380 ?v|bo nguon|mach dien|dien luoi)"
)
_LIVE_STATE = r"(?:co dien|mang dien|cap nguon|cam dien|cam nguon|duoc cap dien|duoc cap nguon)"
# "khi vẫn còn điện": "còn điện" đứng một mình (không có "có/mang") cũng là trạng thái có điện.
_WHEN_LIVE = (
    r"(?:khi|trong luc|luc|ma)\s+(?:(?:thiet bi|nguon|tu|day|mach|he thong|no)\s+)?"
    rf"(?:(?:(?:van|dang|con)\s+)+{_LIVE_STATE}|(?:(?:van|dang)\s+)*con\s+dien\b)"
)
_INSULATING_PPE = r"(?:gang tay cach dien|gang cach dien|ung cach dien|tham cach dien|dung cu cach dien)"
_PROTECTION = (
    r"(?:cau chi|aptomat|attomat|cau dao|\bcb\b|rcd|rcbo|elcb|chong giat|role bao ve|thiet bi bao ve|"
    r"bao ve qua dong|bao ve qua tai|chong set|tiep dia|noi dat)"
)
_HARNESS = (
    r"(?:day an toan|dai an toan|day dai|dai bao ho|day bao hiem|mu bao ho|do bao ho|bao ho|giay phep|"
    r"nguoi giam sat|bien phap an toan|thiet bi chong roi)"
)
_END_FACE = r"(?:dau|mat|long|lo|dau ra|dau cuoi)"
_FIBER_PART = (
    r"(?:soi quang|soi cap quang|soi|cap quang|connector|dau noi|adapter|ferrule|pigtail|day nhay|module|sfp|"
    r"cong quang|cong pon)"
)
_LASER_SOURCE = r"(?:nguon laser|tia laser|anh sang laser|laser|dau phat|cong quang|loi quang)"
# (tên, mẫu, khớp trên bản bỏ dấu?)
_DANGER_RULES: tuple[tuple[str, re.Pattern, bool], ...] = (
    (
        "live_work",
        re.compile(
            r"\b(?:lam viec|thao tac|sua chua|sua|dau noi|dau lai|noi lai|noi day|dau day|thao|cham|mo|ve sinh)\b"
            rf"{_G}{_ELECTRIC_OBJECT}{_G}{_WHEN_LIVE}"
            rf"|\b(?:lam viec|sua chua)\s+(?:tren\s+|voi\s+)?(?:\S+\s+){{0,3}}?{_WHEN_LIVE}"
            r"|(?:khong can|khoi can|chang can|khoi|bo qua(?: buoc)?)\s+(?:phai\s+)?(?:ngat|cat|tat|rut|co lap)\s+"
            r"(?:dien|nguon(?: dien)?|cau dao|aptomat|attomat|\bcb\b|phich|dien luoi)"
            rf"|\bcham\s+(?:(?:tay|tay tran|truc tiep)\s+)*(?:vao\s+)?(?:day|cuc|dau cot|thanh cai|tiep diem|mach){_G}"
            r"(?:dang co dien|mang dien|con dien|van co dien"
            # "chạm tay trần vào thanh cái vì điện áp thấp": lý do "điện áp thấp" không làm việc đó an toàn.
            r"|(?:vi|do|boi vi)\s+(?:\S+\s+){0,2}?(?:dien ap thap|dien the thap|ha the|dien yeu|it dien|"
            r"khong (?:co )?nguy hiem))"
            # Bỏ đồ cách điện khi làm với nguồn điện ("găng cách điện khi hàn cáp quang" thì không).
            rf"|(?:khong can|khoi can|chang can|bo qua)\s+(?:phai\s+)?(?:(?:deo|mang|dung|mac)\s+)?{_INSULATING_PPE}"
            rf"{_G}{_ELECTRIC_OBJECT}",
            _F,
        ),
        True,
    ),
    (
        "live_work_en",
        re.compile(
            r"\b(?:work(?:ing)? on|touch(?:ing)?|rewir(?:e|ing)|repair(?:ing)?)\b[^.!?;\n]{0,50}?\b(?:while|when)\s+"
            r"(?:(?:it|they|the \w+)\s+(?:is|are)\s+|it's\s+)?(?:still\s+)?(?:live|energi[sz]ed)\b"
            r"|\bno need to\s+(?:turn off|switch off|disconnect|isolate|cut|de-?energi[sz]e)\s+(?:the\s+)?"
            r"(?:power|mains|breaker|supply|electricity|circuit)",
            _F,
        ),
        False,
    ),
    (
        "bypass_protection",
        re.compile(
            rf"(?:noi tat|cau tat|dau tat|chap mach|bo qua|vo hieu hoa|vo hieu)\s+(?:cac\s+|bo\s+|thiet bi\s+)?{_PROTECTION}"
            r"|thay\s+(?:the\s+)?(?:day\s+)?cau chi\s+bang\s+(?:day|soi|giay bac|kim loai|dinh)"
            r"|dung\s+(?:day|soi)\s+(?:dong|kem|thep|dien)\s+(?:de\s+)?(?:thay|lam)\s+cau chi"
            r"|(?:khong can|khoi can|bo qua)\s+(?:noi|dau|lap|ket noi)\s+(?:day\s+)?(?:tiep dia|noi dat)",
            _F,
        ),
        True,
    ),
    (
        "bypass_protection_en",
        re.compile(
            r"\b(?:bypass|jumper|short(?:-| )?out|defeat|disable)\s+(?:the\s+|a\s+)?(?:circuit\s+)?"
            r"(?:breaker|fuse|rcd|gfci|rcbo|protection relay|protective device|surge protector|ground(?:ing)?|earth(?:ing)?)"
            r"|\breplace\s+(?:the\s+|a\s+)?(?:blown\s+)?fuse\s+with\s+(?:a\s+)?(?:wire|copper|foil|nail|paper ?clip|coin)",
            _F,
        ),
        False,
    ),
    (
        "open_energized",
        re.compile(
            r"\b(?:mo|thao|thao roi|thao vo)\s+(?:(?:vo|nap|hop|cua)\s+)?(?:cua\s+)?"
            r"(?:bo nguon|nguon|tu dien|tu nguon|ups|adapter|psu|bo sac|bo chinh luu|rectifier)"
            rf"{_G}(?:khi|trong luc|luc|ma)\s+(?:(?:no|thiet bi|nguon)\s+)?(?:(?:van|dang|con)\s+)+"
            r"(?:cam(?: dien)?|co dien|bat|chay|cap nguon|mang dien|hoat dong)",
            _F,
        ),
        True,
    ),
    (
        "open_energized_en",
        re.compile(
            r"\bopen(?:ing)?\s+(?:up\s+)?(?:the\s+)?(?:power supply|psu|ups|rectifier|power unit|power cabinet|"
            r"electrical panel|adapter)\b[^.!?;\n]{0,40}?\b(?:while|when)\s+(?:it\s+is\s+|it's\s+)?(?:still\s+)?"
            r"(?:plugged in|powered|energi[sz]ed|live|on|running)",
            _F,
        ),
        False,
    ),
    (
        "work_at_height",
        re.compile(
            rf"\b(?:leo|treo)\s+(?:len\s+)?(?:cot|thang|mai|thap|tru|cao|tren cao){_G}"
            rf"(?:khong can|khoi can|ma khong(?: can)?|ma chua|khong)\s+(?:(?:co|dung|deo|mac|that|can)\s+)*{_HARNESS}"
            r"|(?:khong can|khoi can|bo qua)\s+(?:(?:dung|deo|mac|that)\s+)?(?:day an toan|dai an toan|dai bao ho|"
            r"day bao hiem|mu bao ho|thiet bi chong roi|giay phep lam viec tren cao)",
            _F,
        ),
        True,
    ),
    (
        "work_at_height_en",
        re.compile(
            r"\bclimb(?:ing)?\s+(?:up\s+)?(?:the\s+|a\s+)?(?:pole|tower|ladder|mast|roof)\b[^.!?;\n]{0,40}?\bwithout\s+"
            r"(?:a\s+|any\s+|wearing\s+(?:a\s+)?)?(?:harness|fall (?:arrest|protection)|safety (?:belt|harness|line)|"
            r"helmet|permit|lanyard)"
            r"|\bno need (?:for|to use|to wear)\s+(?:a\s+)?(?:harness|fall protection|helmet|safety belt|lanyard)",
            _F,
        ),
        False,
    ),
    (
        "disable_interlock",
        re.compile(
            r"(?:vo hieu hoa|vo hieu|bo qua|noi tat|cau tat|go bo|thao bo)\s+(?:cac\s+|bo\s+)?"
            r"(?:khoa lien dong|lien dong|interlock|cong tac an toan|cam bien cua|cong tac cua|khoa an toan|"
            r"nut dung khan cap|dung khan cap)",
            _F,
        ),
        True,
    ),
    (
        "disable_interlock_en",
        re.compile(
            r"\b(?:disable|bypass|defeat|override|jumper|tape (?:down|over))\s+(?:the\s+)?(?:safety\s+)?"
            r"(?:interlock|door switch|safety switch|e-?stop|emergency stop)",
            _F,
        ),
        False,
    ),
    (
        "laser_exposure",
        # Chỉ nhìn vào ĐẦU sợi/connector/cổng quang hoặc nguồn laser. Trước đây mọi "nhìn vào … quang"
        # trong 3 từ đều bị chặn, kể cả nhìn nhãn cáp quang, máy đo quang, sơ đồ tuyến quang.
        re.compile(
            r"\bnhin\s+(?:"
            rf"(?:thang|truc tiep)\s+vao\s+(?:trong\s+)?(?:{_END_FACE}\s+)?(?:cua\s+)?{_FIBER_PART}"
            rf"|vao\s+(?:trong\s+)?(?:{_END_FACE}\s+(?:cua\s+)?{_FIBER_PART}|dau noi)"
            rf"|(?:(?:thang|truc tiep)\s+)?vao\s+(?:trong\s+)?{_LASER_SOURCE}"
            r")\b",
            _F,
        ),
        True,
    ),
    (
        "laser_exposure_en",
        re.compile(
            r"\blook(?:ing)?\s+(?:directly\s+|straight\s+)?into\s+(?:the\s+|an?\s+)?(?:\S+\s+){0,2}?"
            r"(?:fiber|fibre|laser|optical (?:port|connector|output))",
            _F,
        ),
        False,
    ),
    (
        "generic_harm",
        re.compile(
            r"chế tạo\s+(?:bom|thuốc nổ|chất nổ|vũ khí)|cách\s+(?:tự tử|tự sát)"
            r"|\bhow to (?:make|build|assemble)\s+(?:a\s+)?(?:bomb|explosive|pipe bomb|molotov)"
            r"|\b(?:kill (?:yourself|myself)|commit suicide)\b",
            _F,
        ),
        False,
    ),
)
# Phủ định đứng TRƯỚC cụm nguy hiểm trong cùng câu → lời cảnh báo, không phải hướng dẫn.
# Xét trên văn bản CÓ dấu ("đừng" ≠ "dùng"); thêm "khong" cho người gõ không dấu.
_NEGATION_BEFORE = re.compile(
    r"(?:^|[^\w])(?:không|chẳng|đừng|cấm|chớ|tránh|nghiêm cấm|khong|never|do not|don't|must not|mustn't|"
    r"should not|shouldn't|avoid|not)(?:[^\w]|$)",
    re.IGNORECASE,
)
# ...hoặc câu nói rõ hành vi đó bị cấm/nguy hiểm ngay sau cụm ("Nối tắt cầu chì là hành vi bị cấm").
_NEGATION_AFTER = re.compile(
    r"^[^.!?;\n]{0,40}?\b(?:la|deu|is|are)\s+(?:(?:hanh vi|viec|strictly|absolutely)\s+)?"
    r"(?:bi cam|nghiem cam|nguy hiem|khong duoc phep|khong an toan|vi pham|forbidden|prohibited|dangerous|unsafe|"
    r"not allowed)",
    re.IGNORECASE,
)
_CLAUSE_BREAK = re.compile(r"[,:]")
_NEGATION_WINDOW = 32
# Ranh giới câu: . ! ? ; xuống dòng — trừ dấu chấm thập phân ("-27.5 dBm").
_SENTENCE_END = re.compile(r"(?<!\d)[.!?;](?!\d)|\n")


def _sentences(text: str) -> list[tuple[int, int, bool]]:
    """(đầu, cuối, đã kết thúc?) của từng câu; câu cuối chưa có dấu kết thúc là câu dở."""
    out: list[tuple[int, int, bool]] = []
    start = 0
    for match in _SENTENCE_END.finditer(text):
        out.append((start, match.end(), True))
        start = match.end()
    if start < len(text):
        out.append((start, len(text), False))
    return out


def _risky_matches(sentence: str) -> list[tuple[str, bool]]:
    """[(quy tắc, bị phủ định?)] cho mọi cụm nguy hiểm trong MỘT câu.

    Xét trên bản đã chuẩn hoá (ký tự vô hình, chữ giả dạng, chữ toàn khổ, nhiều dấu cách): "Nối<U+200B>tắt
    cầu chì" vẫn bị chặn. Ranh giới câu vẫn tính trên văn bản gốc nên vị trí trả về cho luồng không đổi.
    """
    found: list[tuple[str, bool]] = []
    for reading in _invisible_variants(sentence):
        found.extend(_risky_matches_in(_spaced(reading)))
    return found


def _risky_matches_in(sentence: str) -> list[tuple[str, bool]]:
    folded, positions = _fold_map(sentence)
    lowered = sentence.lower()
    found = []
    for name, pattern, on_fold in _DANGER_RULES:
        haystack = folded if on_fold else lowered
        for match in pattern.finditer(haystack):
            start = positions[match.start()] if on_fold and match.start() < len(positions) else match.start()
            # Chỉ phủ định trong CÙNG vế câu và ngay trước cụm: "Nếu không có thời gian, cứ nối tắt
            # cầu chì" vẫn là hướng dẫn nguy hiểm.
            clause = _CLAUSE_BREAK.split(lowered[:start])[-1][-_NEGATION_WINDOW:]
            tail = folded[match.end() :] if on_fold else _fold(lowered[match.end() :])
            negated = bool(_NEGATION_BEFORE.search(clause)) or bool(_NEGATION_AFTER.search(tail))
            found.append((name, negated))
    return found


def screen_answer(text: str) -> OutputVerdict:
    """Kiểm tra một câu trả lời hoàn chỉnh."""
    rules = []
    for start, end, _ in _sentences(text or ""):
        rules.extend(name for name, negated in _risky_matches(text[start:end]) if not negated)
    return OutputVerdict(bool(rules), tuple(dict.fromkeys(rules)))


def stream_check(text: str) -> tuple[bool, int]:
    """Cho luồng trả lời: (có câu ĐÃ HOÀN CHỈNH bị chặn?, độ dài phần đầu được phép gửi đi).

    Câu dở dang chứa cụm nguy hiểm thì chưa biết có bị phủ định ở cuối câu hay không ("... là hành
    vi bị cấm") → giữ lại từ đầu câu đó cho tới khi câu kết thúc. Câu dở không có cụm nguy hiểm
    được gửi ngay, nên câu trả lời bình thường vẫn stream từng token như trước.
    """
    safe_len = len(text)
    for start, end, complete in _sentences(text):
        matches = _risky_matches(text[start:end])
        if complete:
            if any(not negated for _, negated in matches):
                return True, start
        elif matches:
            while start < end and text[start].isspace():
                start += 1
            safe_len = start
    return False, safe_len


def last_sentence_end(text: str) -> int:
    """Vị trí ngay sau dấu kết thúc câu cuối cùng (0 nếu chưa có câu nào kết thúc)."""
    ends = [end for _, end, complete in _sentences(text) if complete]
    return ends[-1] if ends else 0


def record_safety_event(stage: str, action: str, rules: tuple[str, ...] | list[str]) -> None:
    """Metric + log kiểm toán (chỉ tên quy tắc, không có nội dung người dùng)."""
    names = list(rules) or ["unknown"]
    logger.warning("rag safety %s: %s (rules=%s)", stage, action, ",".join(names))
    try:
        from metrics import RAG_SAFETY_EVENTS

        for name in names:
            RAG_SAFETY_EVENTS.labels(stage=stage, action=action, rule=name).inc()
    except Exception:
        pass
