"""Chọn tầng trả lời trước khi gọi AI: câu đã có (cache) → trích tài liệu → từ chối → AI.

Mục tiêu: câu hỏi lặp lại hoặc trả lời được NGUYÊN VĂN từ tài liệu thì không tốn token LLM.
Nguyên tắc: "không chắc → để AI trả lời" — mọi phép so khớp ở đây đều bảo thủ.

Tầng (ghi vào tin nhắn + metric):
- ``cache``   — câu trả lời AI đã có cho đúng câu hỏi, đúng kho, đúng phiên bản tài liệu.
- ``docs``    — trích nguyên văn đoạn tài liệu khớp rõ ràng (không gọi AI).
- ``refused`` — kho trống hoặc độ liên quan quá thấp: từ chối cố định (PRD M6), không gọi AI.
- ``blocked`` — bộ lọc chèn lệnh (đầu vào) hoặc bộ lọc nội dung nguy hiểm (đầu ra) đã chặn.
- ``llm``     — gọi mô hình như trước.

Độ liên quan và độ khớp đoạn trích là chỉ số TỪ VỰNG (tỉ lệ từ nội dung của câu hỏi có trong
đoạn), không phải điểm ngữ nghĩa: không phụ thuộc mô hình embedding nên hiệu chỉnh được offline
trên bộ eval (``backend/scripts/calibrate_answer_tiers.py``). Câu diễn đạt lại hoàn toàn khác từ
với tài liệu có thể bị điểm thấp — vì vậy ngưỡng từ chối đặt rất thấp và có thể tắt bằng env.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from rag.bm25 import fold_accents, tokenize

TIER_CACHE = "cache"
TIER_DOCS = "docs"
TIER_LLM = "llm"
TIER_REFUSED = "refused"
TIER_BLOCKED = "blocked"
TIERS = (TIER_CACHE, TIER_DOCS, TIER_LLM, TIER_REFUSED, TIER_BLOCKED)
# Chỉ tầng này tiêu hạn mức câu hỏi/ngày và khoản đặt trước ngân sách AI.
BILLABLE_TIERS = frozenset({TIER_LLM})

LOW_RELEVANCE_MESSAGE = (
    "Tôi chỉ trả lời dựa trên tài liệu đã tải lên, và không tìm thấy đoạn nào đủ liên quan tới câu hỏi "
    "này — nên không thể trả lời để tránh đoán sai.\n\n"
    "- Hỏi lại bằng đúng thuật ngữ, mã lỗi hoặc tên thiết bị có trong tài liệu.\n"
    "- Hoặc tải thêm tài liệu có nội dung này ở mục Tài liệu."
)


# ----------------------------------------------------------------------------- chuẩn hoá câu hỏi
def normalize_question(text: str) -> str:
    """Khoá so khớp câu hỏi lặp lại: Unicode NFC, chữ thường, gộp dấu câu + khoảng trắng.

    KHÔNG bỏ dấu tiếng Việt: "mã" và "má" là hai câu hỏi khác nhau.
    """
    text = unicodedata.normalize("NFC", text or "").casefold()
    return " ".join(re.sub(r"[\W_]+", " ", text).split())


# ----------------------------------------------------------------------------- từ nội dung
_TOKEN_RE = re.compile(r"[^\W_]+(?:[-/][^\W_]+)*", re.UNICODE)
# Hư từ / từ hỏi và từ "meta" của câu hỏi ("theo tài liệu", "cho tôi biết"): có mặt ở mọi câu nên
# không phân biệt được đoạn nào liên quan hơn. So khớp trên bản CÓ dấu: bỏ dấu thì "đỏ" (màu đèn)
# trùng "đó", "lỗi" trùng "lời", "thời" trùng "thôi" — mất đúng những từ quan trọng nhất.
_STOPWORDS = frozenset(
    """
    là và của có không cho những nào gì thì được khi trong một các cần phải với để này đó về hay hoặc nếu
    đã đang sẽ từ theo tại ở ra vào lên như bằng làm mình tôi bạn chúng vậy sao bao nhiêu mà còn chưa nhất
    ai đâu à ạ nhé nha ơi xin hỏi giúp biết vui lòng em anh chị hả ừ thôi rồi liệu câu trả lời trên dưới
    trước sau lại nữa cũng rất quá hơn mỗi từng thế nay sđt tài liệu
    """.split()
)
# Người gõ không dấu: chỉ bỏ các hư từ không trùng với từ nội dung khi bỏ dấu (KHÔNG có "do"=đỏ,
# "loi"=lỗi, "ma"=mã, "tra"=tra, "thoi"=thời, "ban"=bản, "bao"=báo, "cau"=cầu…).
_STOPWORDS_PLAIN = frozenset(
    """
    la va cua co khong cho nhung nao gi thi duoc khi trong mot cac can phai voi de nay ve hay hoac neu da
    dang se tu theo tai o ra vao len nhu bang lam minh toi chung vay sao nhieu con chua nhat ai dau a ah
    nhe nha oi xin hoi giup biet vui long em anh chi u ak roi sdt
    the of to in on for and or is are was be do does did can could i my me it this that with what which
    how why who when where an a please tell about by from as at
    """.split()
)
_HAS_DIGIT = re.compile(r"\d")
_HAS_ALPHA = re.compile(r"[^\W\d_]")


def _is_code(term: str) -> bool:
    """Mã kỹ thuật (E-204, GPON-2412B, X99): chữ lẫn số — rất đặc hiệu nên tính trọng số gấp đôi."""
    return bool(_HAS_DIGIT.search(term) and _HAS_ALPHA.search(term))


def question_terms(text: str) -> dict[str, int]:
    """Từ nội dung của câu hỏi (bỏ hư từ) → trọng số (mã kỹ thuật = 2).

    GIỮ dấu: "Hà Nội" không được khớp "nói" (bỏ dấu cả hai thì trùng "noi"). Người gõ không dấu
    ("ho so e204") vẫn khớp vì tokenize() của đoạn tài liệu có thêm bản bỏ dấu.
    """
    terms: dict[str, int] = {}
    for term in _TOKEN_RE.findall(unicodedata.normalize("NFC", text or "").lower()):
        if len(term) <= 1 or term in _STOPWORDS:
            continue
        if term == fold_accents(term) and term in _STOPWORDS_PLAIN:
            continue
        terms[term] = 2 if _is_code(term) else 1
    return terms


def _passage_terms(text: str) -> set[str]:
    # tokenize của BM25: bản có dấu + bản bỏ dấu, phần con và bản viết liền của mã ("E-204" ↔ "e204").
    return set(tokenize(text))


def coverage(terms: dict[str, int], passage_terms: set[str]) -> float:
    total = sum(terms.values())
    if not total:
        return 0.0
    return sum(weight for term, weight in terms.items() if term in passage_terms) / total


def relevance(question: str, chunks) -> float | None:
    """Tỉ lệ từ nội dung của câu hỏi có mặt trong các đoạn đã truy hồi (0..1, từ vựng).

    Tính trên HỢP các đoạn: câu hỏi nhiều nguồn ("E-204 và E-310 khác nhau thế nào") có mỗi phần
    nằm ở một đoạn. None khi câu hỏi không có từ nội dung nào (không đủ tín hiệu để từ chối).
    """
    terms = question_terms(question)
    if not terms:
        return None
    found: set[str] = set()
    for row in chunks:
        found |= _passage_terms(row[0])
    return coverage(terms, found)


# ----------------------------------------------------------------------------- câu nối tiếp
# Câu tự đủ nghĩa giữa hội thoại được xử lý như câu hỏi đầu: dùng/lưu cache, bị từ chối khi lạc đề, và
# gửi AI KHÔNG kèm lịch sử (để câu trả lời lưu cache không phụ thuộc lượt trước). Câu nối tiếp giữ
# hành vi cũ. Hướng sai nguy hiểm là coi câu nối tiếp là tự đủ nghĩa (AI mất ngữ cảnh), nên quy tắc
# rộng tay: có dấu hiệu tham chiếu lượt trước, hoặc quá ít từ nội dung để tự đứng → câu nối tiếp.
_FOLLOW_UP_WORDS = frozenset("đó này kia ấy nó họ vậy nữa".split())
_FOLLOW_UP_PHRASES = re.compile(
    r"""(?ix)
    ^\s*(?:(?:ok|okay|ừ|ừm|vâng|dạ|à|ờ|được)\s*[,.!]?\s+)?(?:còn|thế(?!\s+nào)|vậy|và|rồi|nhưng|nếu\s+thế)\b
  | ^\s*(?:ngoài\s+ra|tương\s+tự|ý\s+(?:bạn|anh|chị|em)\s+(?:là|nói))\b
  | \bthì\s+sao\b | \bthế\s+thì\b | \bvậy\s+thì\b
  | \b(?:ở|như|nói|kể|bên|phía|câu|mục|phần)\s+trên\b | \btrên\s+kia\b
  | \b(?:rõ|chi\s+tiết|cụ\s+thể|kỹ|dễ\s+hiểu)\s+hơn\b
  | \b(?:vừa\s+(?:rồi|nói|hỏi)|lúc\s+nãy|ban\s+nãy|câu\s+trước|lần\s+trước|như\s+đã\s+nói)\b
  | \b(?:it|its|that|this|these|those|they|them|above|previous|earlier|more)\b
  | \b(?:what|how)\s+about\b | \band\s+then\b
  | ^\s*(?:and\s+)?(?:the\s+)?same\s+(?:for|with|goes|thing|applies|question)\b
  | \b(?:elaborate|expand\s+on|tell\s+me\s+more|go\s+on)\b
    """
)
# Người gõ không dấu: chỉ các cụm không trùng nghĩa khi bỏ dấu ("do" có thể là "đỏ" nên không dùng).
_FOLLOW_UP_PLAIN = re.compile(
    r"""(?ix)
    ^\s*(?:(?:ok|okay|vang)\s*[,.!]?\s+)?(?:con|the\s+con|vay\s+con)\b
  | ^\s*(?:ngoai\s+ra|tuong\s+tu|y\s+ban\s+(?:la|noi))\b
  | \bthi\s+sao\b | \bvay\s+thi\b | \bthe\s+thi\b | \bcai\s+(?:do|nay|kia)\b | \bdieu\s+(?:do|nay)\b
  | \b(?:o|nhu|noi|ke)\s+tren\b | \b(?:ro|chi\s+tiet|cu\s+the)\s+hon\b
    """
)
_MIN_STANDALONE_TERMS = 3


def is_follow_up(question: str) -> bool:
    """Câu hỏi có dựa vào lượt trước không ("Còn E-311 thì sao?", "Cái đó là gì?", "Tại sao?")."""
    text = " ".join(unicodedata.normalize("NFC", question or "").lower().split())
    if len(question_terms(text)) < _MIN_STANDALONE_TERMS:
        return True
    words = set(_TOKEN_RE.findall(text))
    if words & _FOLLOW_UP_WORDS or _FOLLOW_UP_PHRASES.search(text):
        return True
    return text == fold_accents(text) and bool(_FOLLOW_UP_PLAIN.search(text))


# ----------------------------------------------------------------------------- câu hỏi cần suy luận
# Hỏi cách làm / lý do / lời khuyên / so sánh / xác nhận đúng-sai: một đoạn trích nguyên văn
# không trả lời đúng kiểu câu hỏi này → luôn để AI (có quy tắc an toàn + bộ lọc đầu ra).
_REASONING = re.compile(
    r"""(?ix)
    \b(?:
        lam\s+(?:sao|the\s+nao|gi|cach\s+nao) | the\s+nao | ra\s+sao | tai\s+sao | vi\s+sao | do\s+dau
      | nen | co\s+nen | khuyen | goi\s+y | de\s+xuat | tu\s+van | huong\s+dan | cach
      | so\s+sanh | khac\s+nhau | khac\s+gi | khac | giong | phan\s+biet | uu\s+diem | nhuoc\s+diem
      | khac\s+phuc | xu\s+ly | sua | chua\s+tri | giai\s+quyet | giai\s+thich | nguyen\s+nhan | danh\s+gia
      | kiem\s+tra\s+gi | phai\s+lam | lam\s+gi | tiep\s+theo | buoc\s+nao | neu\s+nhu | gia\s+su
      | dung\s+khong | phai\s+khong | co\s+phai | chac\s+chan | xac\s+nhan\s+giup | hay\s+khong | hay\s+chua
      | how | why | should | compare | comparison | difference | differ | versus | vs | fix | troubleshoot
      | recommend | suggest | advise | explain | what\s+if | is\s+it | can\s+i | step\s+by\s+step
    )\b
    """
)
# Câu hỏi có/không ("... có ... không?", "... chưa?"): đoạn trích không tự nói "có" hay "không".
_YES_NO_TAIL = re.compile(r"(?i)\b(?:khong|chua|ko|nhi|sao)\s*[?.!]*\s*$")
# "A hay B?" — xét trên bản CÓ dấu: "hãy" (mệnh lệnh) bỏ dấu cũng thành "hay".
_ALTERNATIVE = re.compile(r"(?i)\bhay\b")


def is_reasoning_question(question: str) -> bool:
    accented = " ".join(unicodedata.normalize("NFC", question or "").lower().split())
    folded = fold_accents(accented)
    return bool(_REASONING.search(folded) or _YES_NO_TAIL.search(folded) or _ALTERNATIVE.search(accented))


# ----------------------------------------------------------------------------- tầng trích tài liệu
@dataclass(frozen=True)
class DocsThresholds:
    min_coverage: float
    min_lead: float
    min_new_terms: int
    max_chunks: int = 3


@dataclass(frozen=True)
class DocsAnswer:
    text: str
    reference_id: str
    source: str
    passage: str
    coverage: float


@dataclass(frozen=True)
class PassageCandidate:
    """Một đoạn trích nguyên văn (một mục SOP, hoặc một câu) trong các đoạn đầu, đã chấm điểm."""

    coverage: float  # tỉ lệ từ nội dung của câu hỏi có trong đoạn trích
    new_terms: int  # số từ nội dung của đoạn trích KHÔNG có trong câu hỏi (thông tin mới = câu trả lời)
    rank: int  # thứ hạng đoạn sau rerank (0 = đầu)
    passage: str
    source: str


_LINE_SPLIT = re.compile(r"\n+")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+")
# Tiêu đề mục "3. Mã mẫu" của SOP: một mục (tiêu đề + nội dung ngay dưới) là đơn vị trích tự nhiên.
_HEADING = re.compile(r"^\d+(?:\.\d+)*\.?\s+\S")
_MIN_PASSAGE_TERMS = 4
_MAX_SECTION_CHARS = 700


def _is_heading(line: str) -> bool:
    # "2. Phân loại trong môi trường mẫu": có số thứ tự, ngắn, không kết thúc như một câu.
    # Mục liệt kê "1. Ngắt nguồn trước khi kiểm tra." có dấu chấm cuối → là nội dung, không phải tiêu đề.
    return bool(_HEADING.match(line)) and len(line) <= 80 and not line.rstrip().endswith((".", ";", "!", "?", ":"))


def _passages(text: str) -> list[str]:
    """Đoạn trích nguyên văn: cả mục SOP (tiêu đề + nội dung) nếu ngắn; còn lại từng câu.

    Trích cả mục thay vì từng câu: câu trả lời thường nằm ở câu không lặp lại chữ của câu hỏi
    ("Bàn giao ca chưa xong" → câu ngay dưới tiêu đề mới liệt kê việc cần ghi).
    """
    lines = [line.strip() for line in _LINE_SPLIT.split(text or "") if line.strip()]
    sections: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if _is_heading(line):
            if current:
                sections.append(current)
            current = [line]
        elif current and _is_heading(current[0]):
            current.append(line)
        else:
            sections.append([line])  # dòng không thuộc mục nào (tiêu đề tài liệu, mã tài liệu...)
    if current:
        sections.append(current)
    out = []
    for section in sections:
        body = section[1:] if _is_heading(section[0]) else section
        if not body:
            continue
        joined = "\n".join(section)
        if len(joined) <= _MAX_SECTION_CHARS:
            out.append(joined)
            continue
        for line in body:
            out.extend(s.strip() for s in _SENTENCE_SPLIT.split(line) if s.strip())
    return out


def passage_candidates(question: str, chunks, max_chunks: int = 3) -> list[PassageCandidate]:
    """Mọi câu ứng viên (đã loại câu quá ngắn và câu thiếu mã kỹ thuật của câu hỏi).

    Rỗng khi câu hỏi cần suy luận hoặc có < 2 từ nội dung. Dùng chung cho docs_answer() và
    script hiệu chỉnh ngưỡng (backend/scripts/calibrate_answer_tiers.py).
    """
    if not chunks or is_reasoning_question(question):
        return []
    terms = question_terms(question)
    if len(terms) < 2:
        return []
    codes = {term for term in terms if _is_code(term)}
    out = []
    for rank, row in enumerate(list(chunks)[:max_chunks]):
        text, source = row[0], row[1]
        for passage in _passages(text):
            words = set(question_terms(passage))
            if len(words) < _MIN_PASSAGE_TERMS:
                continue
            found = _passage_terms(passage)
            if codes and not codes <= found:
                continue  # mã lỗi/model của câu hỏi phải nằm ngay trong đoạn trích
            out.append(PassageCandidate(coverage(terms, found), len(words - set(terms)), rank, passage, source))
    return out


def select_passage(candidates: list[PassageCandidate], thresholds: DocsThresholds) -> PassageCandidate | None:
    usable = [c for c in candidates if c.new_terms >= thresholds.min_new_terms and c.rank < thresholds.max_chunks]
    if not usable:
        return None
    best = max(usable, key=lambda c: (c.coverage, -c.rank))
    if best.coverage < thresholds.min_coverage:
        return None
    # Tài liệu NGUỒN khác cũng có câu khớp gần bằng → mơ hồ, để AI đọc cả hai.
    rival = max((c.coverage for c in candidates if c.source != best.source), default=0.0)
    if best.coverage - rival < thresholds.min_lead:
        return None
    return best


def docs_answer(question: str, chunks, thresholds: DocsThresholds) -> DocsAnswer | None:
    """Đoạn trích nguyên văn trả lời được câu hỏi, hoặc None (→ tầng sau).

    Điều kiện (đều phải đạt — không chắc thì để AI):
    - câu hỏi tra cứu (không hỏi cách làm/lý do/so sánh/có-không) và có ≥ 2 từ nội dung;
    - một câu trong ``max_chunks`` đoạn đầu (cộng tiêu đề mục/tài liệu của nó) phủ ≥ ``min_coverage``
      từ nội dung của câu hỏi (mã kỹ thuật trọng số 2, và MỌI mã trong câu hỏi phải nằm trong câu);
    - câu đó mang thêm ≥ ``min_new_terms`` từ nội dung KHÔNG có trong câu hỏi (tiêu đề mục lặp lại
      đúng chữ của câu hỏi không phải là câu trả lời);
    - không tài liệu NGUỒN khác nào có câu khớp gần bằng (cách ≥ ``min_lead``).
    """
    best = select_passage(passage_candidates(question, chunks, thresholds.max_chunks), thresholds)
    if best is None:
        return None
    reference = f"E{best.rank + 1}"
    quoted = "\n>\n".join(f"> {line}" for line in best.passage.split("\n"))
    # Chỉ đoạn trích nguyên văn + nhãn 【E#】 (tên tài liệu hiện ở khung bằng chứng của nhãn đó);
    # "không dùng AI" hiển thị bằng huy hiệu answer_tier, không chèn câu nào không có trong tài liệu.
    text = f"{quoted} 【{reference}】"
    return DocsAnswer(text, reference, best.source, best.passage, best.coverage)


# ----------------------------------------------------------------------------- đo đếm
def record_answer_tier(channel: str, tier: str) -> None:
    """Đếm tầng đã trả lời (Prometheus). Không bao giờ làm hỏng luồng trả lời."""
    try:
        from metrics import RAG_ANSWER_TIERS

        RAG_ANSWER_TIERS.labels(channel=channel, tier=tier if tier in TIERS else "llm").inc()
    except Exception:
        pass
