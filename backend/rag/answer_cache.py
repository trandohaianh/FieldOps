"""Tầng 1 — câu trả lời AI đã có, lưu bền trong CSDL ứng dụng (SQLite/PostgreSQL).

Khoá = sha256 của:
- kho tài liệu (``user_<id>`` hoặc ``workspace_<id>``) — KHÔNG BAO GIỜ dùng chung giữa người/đội;
- phiên bản kho (``rag.document_lifecycle``: đổi mỗi lần nạp/xoá tài liệu) — tài liệu đổi là trượt;
- mô hình hiệu lực (provider:model) và dấu phiên bản quy tắc prompt;
- bộ lọc tài liệu (chat có thể hỏi riêng một file);
- câu hỏi đã chuẩn hoá (NFC, chữ thường, gộp dấu câu/khoảng trắng — giữ dấu tiếng Việt).

Chỉ lưu câu hỏi KHÔNG có lịch sử hội thoại (câu đầu cuộc trò chuyện, /v1/ask, widget mới, trợ lý ca):
câu hỏi nối tiếp ("còn bước 2 thì sao?") phụ thuộc ngữ cảnh, và băm cả lịch sử thì gần như không
bao giờ trùng lại — chỉ tốn chỗ và giữ thêm nội dung hội thoại. Trợ lý ca hiện trường: câu hỏi gửi
AI đã chứa bối cảnh ca (model, triệu chứng, khu vực — đã che dữ liệu cá nhân) nên khoá tự gắn với
bối cảnh ca; đổi triệu chứng là trượt.

Lưu kèm bộ bằng chứng (đoạn trích nguyên văn + SHA-256 + phiên bản) nên câu trả lời lấy lại vẫn
hiện nguồn và vẫn qua ``audit_citations``. Không lưu nguyên văn câu hỏi.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import DateTime, Integer, String, Text, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from database import Base
from rag.answer_tiers import normalize_question

logger = logging.getLogger(__name__)
CACHE_FORMAT = "fieldops-answer-cache-v1"


class RagAnswerCache(Base):
    __tablename__ = "rag_answer_cache"

    id: Mapped[int] = mapped_column(primary_key=True)
    cache_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    scope: Mapped[str] = mapped_column(String(64), index=True)  # tên kho: user_<id> / workspace_<id>
    revision: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(160))
    answer: Mapped[str] = mapped_column(Text)
    sources_json: Mapped[str] = mapped_column(Text, default="[]")
    evidence_json: Mapped[str] = mapped_column(Text)
    hits: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    last_hit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


@dataclass(frozen=True)
class CachedAnswer:
    answer: str
    sources: list[str]
    bundle: dict


def ttl_days() -> int:
    import config

    return max(1, int(config.RAG_ANSWER_CACHE_TTL_DAYS))


def enabled() -> bool:
    import config

    return bool(config.RAG_ANSWER_CACHE_ENABLED)


def effective_model() -> str:
    import config

    model = config.OLLAMA_MODEL if config.LLM_PROVIDER == "ollama" else config.LLM_MODEL
    return f"{config.LLM_PROVIDER}:{model}"


def _prompt_version() -> str:
    from rag.prompt import SYSTEM_PROMPT

    return hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:16]


def answer_cache_key(*, collection: str, revision: str, model: str, question: str, source: str | None = None) -> str:
    payload = [CACHE_FORMAT, collection, revision, model, _prompt_version(), source or "", normalize_question(question)]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def _sessions():
    import database

    return database.SessionLocal()


def lookup(key: str, *, scope: str, revision: str, now: datetime | None = None) -> CachedAnswer | None:
    """Câu trả lời còn hạn cho đúng khoá + kho + phiên bản, hoặc None. Lỗi CSDL → None (gọi AI)."""
    from rag.evidence import read_bundle

    now = now or datetime.now(UTC)
    try:
        with _sessions() as db:
            row = db.scalar(
                select(RagAnswerCache).where(
                    RagAnswerCache.cache_key == key,
                    RagAnswerCache.scope == scope,
                    RagAnswerCache.revision == revision,
                    RagAnswerCache.expires_at > now,
                )
            )
            if row is None:
                return None
            stored = json.loads(row.evidence_json)
            bundle = read_bundle(row.evidence_json)
            # Đoạn trích hỏng dấu vân tay / sai phiên bản thì không trả lại như bằng chứng hợp lệ.
            if len(bundle["evidence"]) != len(stored.get("evidence") or []) or bundle.get("collection") != scope:
                return None
            if any(item.get("collection_revision") not in {revision, None} for item in bundle["evidence"]):
                return None
            row.hits = (row.hits or 0) + 1
            row.last_hit_at = now
            answer, sources = row.answer, json.loads(row.sources_json or "[]")
            db.commit()
            return CachedAnswer(answer, sources, bundle)
    except Exception as exc:
        logger.warning("Answer cache lookup failed (%s)", type(exc).__name__)
        return None


def store(key: str, *, scope: str, revision: str, answer: str, sources: list[str], bundle: dict) -> None:
    """Ghi (hoặc ghi đè) một câu trả lời. Dọn luôn bản ghi hết hạn. Lỗi chỉ ghi log."""
    now = datetime.now(UTC)
    try:
        with _sessions() as db:
            db.execute(delete(RagAnswerCache).where(RagAnswerCache.expires_at <= now))
            db.execute(delete(RagAnswerCache).where(RagAnswerCache.cache_key == key))
            db.add(
                RagAnswerCache(
                    cache_key=key,
                    scope=scope,
                    revision=revision,
                    model=effective_model(),
                    answer=answer,
                    sources_json=json.dumps(list(sources), ensure_ascii=False),
                    evidence_json=json.dumps(bundle, ensure_ascii=False),
                    hits=0,
                    created_at=now,
                    expires_at=now + timedelta(days=ttl_days()),
                )
            )
            db.commit()
    except IntegrityError:
        pass  # hai lượt trượt cùng lúc cùng ghi một khoá: bản kia đã có
    except Exception as exc:
        logger.warning("Answer cache store failed (%s)", type(exc).__name__)


def purge_expired(db: Session, now: datetime | None = None) -> int:
    result = db.execute(delete(RagAnswerCache).where(RagAnswerCache.expires_at <= (now or datetime.now(UTC))))
    return int(result.rowcount or 0)


def purge_scope(db: Session, scope: str) -> int:
    """Xoá mọi câu trả lời đã lưu của một kho (xoá tài khoản / xoá đội). Không commit."""
    result = db.execute(delete(RagAnswerCache).where(RagAnswerCache.scope == scope))
    return int(result.rowcount or 0)
