"""Chuỗi RAG per-user: định tuyến tầng trả lời trước, chỉ gọi LLM khi thật cần.

    plan_rag_answer()  →  lọc chèn lệnh → cache → truy hồi → kho trống / độ liên quan thấp
                          → trích nguyên văn tài liệu → (còn lại) LLM
    stream_rag_answer() / answer_rag_once()  →  phát lại câu trả lời có sẵn, hoặc gọi LLM
                          (kiểm nhãn trích dẫn + bộ lọc nội dung nguy hiểm), lưu cache khi xong.

Router gọi plan_rag_answer() TRƯỚC khi giữ hạn mức/ngân sách: chỉ tầng ``llm`` mới giữ chỗ.
Gọi stream/once không kèm ``plan`` = đường cũ (truy hồi rồi gọi LLM, không qua tầng nào).
"""

import asyncio
import logging
import threading
from collections.abc import AsyncIterator
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from typing import Any

import config
from costs.context import bind_context
from rag import answer_cache
from rag.answer_tiers import (
    LOW_RELEVANCE_MESSAGE,
    TIER_BLOCKED,
    TIER_CACHE,
    TIER_DOCS,
    TIER_LLM,
    TIER_REFUSED,
    DocsThresholds,
    docs_answer,
    is_follow_up,
    relevance,
)
from rag.document_lifecycle import read_revision
from rag.evidence import audit_citations, capture_evidence, evidence_context
from rag.ingest import _collection_name
from rag.llm import generate_text, stream_text
from rag.prompt import build_gemini_prompt, format_context
from rag.retriever import retrieve
from rag.safety import (
    INJECTION_REFUSAL,
    SAFETY_FALLBACK,
    last_sentence_end,
    record_safety_event,
    screen_answer,
    screen_question,
    stream_check,
)

logger = logging.getLogger(__name__)
RAG_ERROR_MESSAGE = "Không thể hoàn tất câu trả lời RAG. Vui lòng thử lại."
_STREAM_BUFFER_SIZE = 16
_STREAM_CHUNK_CHARS = 512
# Hai giới hạn tách nhau: _STREAM_SLOTS là số luồng trả lời ĐANG phục vụ client (trả lại ngay khi
# client ngắt), _STREAM_THREADS là số luồng provider còn sống (một luồng có thể kẹt trong lệnh đọc
# socket tới LLM_REQUEST_TIMEOUT_SEC sau khi client đã đi). Trước đây chỉ có một semaphore do luồng
# provider giữ: 8 client ngắt giữa chừng làm RAG từ chối mọi người trên worker đó tới 60 s.
_STREAM_SLOTS = threading.BoundedSemaphore(8)
_STREAM_THREADS = threading.BoundedSemaphore(32)
# Bộ lọc đầu ra khi stream chỉ xét lại phần chưa xác nhận an toàn; câu dài bất thường (không có dấu
# kết thúc) thì chỉ giữ cửa sổ cuối để công kiểm tra không tăng theo bình phương độ dài.
_SAFETY_WINDOW = 2000


class RagGenerationError(RuntimeError):
    """Public-safe generation failure; no provider details in the response."""

    def __init__(self):
        super().__init__(RAG_ERROR_MESSAGE)


def _unique_sources(chunks: list[tuple[str, str, int | None]]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for _, source, _ in chunks:
        if source not in seen:
            seen.add(source)
            out.append(source)
    return out


def _iter_tokens(prompt: str):
    yield from stream_text(prompt)


_NO_DOC_MSG = (
    "Tôi chỉ trả lời dựa trên tài liệu đã tải lên (PDF, DOCX, TXT, ảnh), "
    "không trả lời câu hỏi kiến thức chung.\n\n"
    "- Chưa có tài liệu hoặc chưa lập chỉ mục: vào mục Tài liệu, tải file lên rồi hỏi lại.\n"
    "- Đã có tài liệu: hỏi đúng nội dung trong file (kể cả chữ trong ảnh)."
)


# ============================================================================ kế hoạch trả lời
@dataclass
class AnswerPlan:
    """Kết quả định tuyến: tầng nào trả lời, và mọi thứ cần để phát lại hoặc gọi LLM."""

    tier: str
    question: str  # câu hỏi đưa vào truy hồi/prompt (đã trung hoà nếu cần)
    chunks: list | None = None  # LLM: đoạn đã truy hồi; None = tự truy hồi lúc sinh
    answer: str | None = None  # tầng không gọi LLM: câu trả lời có sẵn
    sources: list[str] = field(default_factory=list)
    bundle: dict | None = None
    reason: str | None = None
    cache_key: str | None = None
    cache_scope: str | None = None
    cache_revision: str | None = None
    # False = câu tự đủ nghĩa giữa hội thoại: gửi AI KHÔNG kèm lịch sử, như câu hỏi đầu, để câu trả lời
    # được lưu cache khớp đúng khoá (khoá không gồm lịch sử).
    with_history: bool = True

    @classmethod
    def deferred(cls, question: str) -> "AnswerPlan":
        """Gọi LLM, truy hồi lúc sinh (đường cũ — không qua tầng nào)."""
        return cls(tier=TIER_LLM, question=question)

    @property
    def needs_model(self) -> bool:
        return self.tier == TIER_LLM


def _fixed_plan(tier: str, question: str, text: str, *, reason: str, chunks=None, collection=None) -> AnswerPlan:
    if chunks is not None:
        bundle = capture_evidence(chunks)
    else:
        bundle = {"schema_version": 1, "collection": collection, "evidence": []}
    bundle["citation_audit"] = audit_citations(text, bundle)
    return AnswerPlan(tier=tier, question=question, answer=text, bundle=bundle, reason=reason)


def _docs_thresholds() -> DocsThresholds:
    return DocsThresholds(
        min_coverage=float(config.RAG_DOCS_MIN_COVERAGE),
        min_lead=float(config.RAG_DOCS_MIN_LEAD),
        min_new_terms=int(config.RAG_DOCS_MIN_NEW_TERMS),
    )


def _observe_chunks(count: int) -> None:
    try:
        from metrics import CHUNKS_RETRIEVED

        CHUNKS_RETRIEVED.observe(count)
    except Exception:
        pass


async def plan_rag_answer(
    user_id: int,
    question: str,
    history: list[dict[str, Any]] | None = None,
    *,
    source: str | None = None,
    workspace_id: int | None = None,
    focus: list[str] | None = None,
    docs_tier: bool = True,
    use_cache: bool = True,
) -> AnswerPlan:
    """Chọn tầng trả lời. Không gọi LLM; chỉ truy hồi (embedding câu hỏi) khi cache trượt.

    ``focus``: các phần văn bản dùng để chấm độ liên quan, lấy điểm cao nhất (trợ lý ca: câu hỏi
    của kỹ thuật viên, và câu hỏi + triệu chứng + model — không gồm phần chỉ dẫn cố định). Lỗi truy
    hồi → RagGenerationError (router trả lỗi công khai, không tính hạn mức vì chưa gọi AI).
    """
    verdict = screen_question(question)
    if verdict.action == "refuse":
        record_safety_event("input", "refused", verdict.rules)
        return _fixed_plan(TIER_BLOCKED, question, INJECTION_REFUSAL, reason="prompt_injection")
    if verdict.action == "neutralize":
        record_safety_event("input", "neutralized", verdict.rules)
        question = verdict.text

    # Câu tự đủ nghĩa giữa hội thoại ("Đèn LOS đỏ thì kiểm tra gì?" hỏi lần hai) không cần lịch sử:
    # xử lý như câu hỏi đầu — dùng/lưu cache, từ chối khi lạc đề, gửi AI không kèm lịch sử. Câu nối
    # tiếp ("Còn cái kia thì sao?") giữ lịch sử và đi thẳng tới AI như trước.
    standalone_mid_conversation = bool(history) and not is_follow_up(question)
    if standalone_mid_conversation:
        history = None

    collection = _collection_name(user_id, workspace_id)
    cacheable = use_cache and answer_cache.enabled() and not history
    if cacheable:
        revision = await asyncio.to_thread(read_revision, config.CHROMA_DIR, collection)
        key = answer_cache.answer_cache_key(
            collection=collection,
            revision=revision,
            model=answer_cache.effective_model(),
            question=question,
            source=source,
        )
        hit = await asyncio.to_thread(answer_cache.lookup, key, scope=collection, revision=revision)
        # Luật lọc đầu ra có thể đã chặt hơn lúc lưu: kiểm lại (rẻ) trước khi phát lại.
        if hit is not None and not screen_answer(hit.answer).blocked:
            bundle = dict(hit.bundle)
            bundle["citation_audit"] = audit_citations(hit.answer, bundle)
            if bundle["citation_audit"]["status"] != "invalid":
                return AnswerPlan(
                    tier=TIER_CACHE,
                    question=question,
                    answer=hit.answer,
                    sources=hit.sources,
                    bundle=bundle,
                    reason="repeat",
                )

    try:
        chunks = await retrieve(user_id, question, source=source, workspace_id=workspace_id)
    except Exception as exc:
        # Truy hồi lỗi (embedding/Chroma/BM25 cùng hỏng) phải thành lỗi công khai, không lộ chi tiết.
        logger.warning("RAG retrieval failed (%s)", type(exc).__name__)
        raise RagGenerationError() from exc
    _observe_chunks(len(chunks))
    if not chunks:
        return _fixed_plan(TIER_REFUSED, question, _NO_DOC_MSG, reason="no_documents", chunks=chunks)

    minimum = float(config.RAG_MIN_RELEVANCE)
    scores = [relevance(text, chunks) for text in (focus or [question])]
    known = [value for value in scores if value is not None]
    score = max(known) if known else None
    # Câu hỏi nối tiếp ("còn cái kia thì sao?") phụ thuộc lịch sử: chữ của riêng nó không đủ để
    # chấm độ liên quan → không từ chối, để AI đọc cả lịch sử.
    if minimum > 0 and not history and score is not None and score < minimum:
        # Không kèm các đoạn đã truy hồi: chúng không đủ liên quan để làm bằng chứng.
        return _fixed_plan(
            TIER_REFUSED,
            question,
            LOW_RELEVANCE_MESSAGE,
            reason="low_relevance",
            collection=getattr(chunks, "collection", None),
        )

    if docs_tier and config.RAG_DOCS_TIER_ENABLED:
        found = docs_answer(question, chunks, _docs_thresholds())
        if found is not None and not screen_answer(found.text).blocked:
            bundle = capture_evidence(chunks)
            bundle["citation_audit"] = audit_citations(found.text, bundle)
            if bundle["citation_audit"]["status"] == "cited":
                return AnswerPlan(
                    tier=TIER_DOCS,
                    question=question,
                    answer=found.text,
                    sources=[found.source],
                    bundle=bundle,
                    reason="verbatim_match",
                )

    plan = AnswerPlan(tier=TIER_LLM, question=question, chunks=chunks, with_history=not standalone_mid_conversation)
    revision = getattr(chunks, "revision", None)
    # Chỉ lưu khi biết chắc phiên bản kho của chính lượt truy hồi này (đổi tài liệu → khoá đổi).
    if cacheable and isinstance(revision, str) and revision:
        plan.cache_scope = collection
        plan.cache_revision = revision
        plan.cache_key = answer_cache.answer_cache_key(
            collection=collection,
            revision=revision,
            model=answer_cache.effective_model(),
            question=question,
            source=source,
        )
    return plan


async def _remember(plan: AnswerPlan | None, text: str, sources: list[str], bundle: dict) -> None:
    if plan is None or not plan.cache_key or not plan.cache_scope or not plan.cache_revision:
        return
    await asyncio.to_thread(
        answer_cache.store,
        plan.cache_key,
        scope=plan.cache_scope,
        revision=plan.cache_revision,
        answer=text,
        sources=list(sources),
        bundle=bundle,
    )


def _set_meta(meta_out: dict | None, tier: str, llm_called: bool) -> None:
    if meta_out is not None:
        meta_out["tier"] = tier
        meta_out["llm_called"] = llm_called


async def _replay(plan: AnswerPlan, include_evidence: bool) -> AsyncIterator[tuple[str, Any]]:
    """Phát lại câu trả lời có sẵn với ĐÚNG định dạng sự kiện của câu trả lời LLM."""
    text = plan.answer or ""
    for start in range(0, len(text), _STREAM_CHUNK_CHARS):
        yield "token", text[start : start + _STREAM_CHUNK_CHARS]
    if include_evidence:
        yield "evidence", dict(plan.bundle or {"schema_version": 1, "collection": None, "evidence": []})
    yield "done", list(plan.sources)


# ============================================================================ sinh câu trả lời
_MAX_HELD_LABEL_CHARS = 64


def _safe_release_point(text: str, released: int) -> int:
    """Vị trí xa nhất có thể gửi mà không cắt ngang một nhãn trích dẫn chưa đóng."""
    from rag.evidence import OPEN_LABEL_BRACKETS

    opening = max(text.rfind(ch, released) for ch in OPEN_LABEL_BRACKETS)
    if opening < 0:
        return len(text)
    tail = text[opening:]
    closed = "】" in tail or "］" in tail
    # Nhãn không chứa xuống dòng và rất ngắn; quá giới hạn thì đó không phải nhãn.
    if closed or "\n" in tail or len(tail) > _MAX_HELD_LABEL_CHARS:
        return len(text)
    return opening


def _blocked_events(bundle: dict, include_evidence: bool, rules) -> list[tuple[str, Any]]:
    record_safety_event("output", "replaced", rules)
    events: list[tuple[str, Any]] = [("replace", SAFETY_FALLBACK)]
    if include_evidence:
        bundle["citation_audit"] = audit_citations(SAFETY_FALLBACK, bundle)
        events.append(("evidence", bundle))
    events.append(("done", []))
    return events


async def stream_rag_answer(
    user_id: int,
    question: str,
    history: list[dict[str, Any]] | None = None,
    source: str | None = None,
    *,
    include_evidence: bool = False,
    plan: AnswerPlan | None = None,
) -> AsyncIterator[tuple[str, str | list[str] | None]]:
    """Sự kiện: ("token", str)… [("replace", str)] [("evidence", dict)] ("done", sources).

    ``replace`` = bộ lọc đầu ra đã thay toàn bộ câu trả lời bằng thông báo an toàn.
    """
    if plan is not None and not plan.needs_model:
        async for event in _replay(plan, include_evidence):
            yield event
        return
    if plan is not None:
        question = plan.question
        if not plan.with_history:
            history = None
    if plan is not None and plan.chunks is not None:
        chunks = plan.chunks
    else:
        chunks = await retrieve(user_id, question, source=source)
        _observe_chunks(len(chunks))
        if not chunks:
            yield ("token", _NO_DOC_MSG)
            if include_evidence:
                bundle = capture_evidence(chunks)
                bundle["citation_audit"] = audit_citations(_NO_DOC_MSG, bundle)
                yield "evidence", bundle
            yield ("done", [])
            return

    bundle = capture_evidence(chunks)
    context = evidence_context(bundle) if include_evidence else format_context(chunks)
    sources = _unique_sources(chunks)
    prompt = build_gemini_prompt(context, question, history)

    yield ("context", context)

    if not _STREAM_SLOTS.acquire(blocking=False):
        raise RagGenerationError()
    if not _STREAM_THREADS.acquire(blocking=False):
        _STREAM_SLOTS.release()
        raise RagGenerationError()
    slot = threading.Lock()  # trả _STREAM_SLOTS đúng một lần, dù consumer hay producer xong trước

    def release_slot() -> None:
        if slot.acquire(blocking=False):
            _STREAM_SLOTS.release()

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue(maxsize=_STREAM_BUFFER_SIZE)
    stopped = threading.Event()

    def publish(event) -> bool:
        # Exactly one pending put per worker. Retrying a timed-out put would
        # duplicate tokens; keep waiting on the same Future instead.
        if stopped.is_set():
            return False
        put = queue.put(event)
        try:
            pending = asyncio.run_coroutine_threadsafe(put, loop)
        except RuntimeError:
            put.close()
            return False
        try:
            while not stopped.is_set():
                try:
                    pending.result(timeout=0.05)
                    return True
                except FutureTimeout:
                    continue
            return False
        except Exception:
            return False
        finally:
            if not pending.done():
                pending.cancel()

    def producer() -> None:
        iterator = None
        try:
            iterator = iter(_iter_tokens(prompt))
            has_text = False
            while not stopped.is_set():
                try:
                    token = next(iterator)
                except StopIteration:
                    break
                if stopped.is_set():
                    return
                if not isinstance(token, str):
                    raise TypeError("Invalid model chunk")
                has_text = has_text or bool(token.strip())
                for start in range(0, len(token), _STREAM_CHUNK_CHARS):
                    if not publish(("token", token[start : start + _STREAM_CHUNK_CHARS])):
                        return
            if not stopped.is_set():
                if not has_text:
                    raise ValueError("Empty model response")
                publish(("done", sources))
        except Exception as exc:
            logger.warning("RAG generation failed (%s)", type(exc).__name__)
            publish(("error", None))
        finally:
            # Only the owner thread may close a running synchronous generator.
            try:
                close = getattr(iterator, "close", None)
                if close is not None:
                    close()
            except Exception as exc:
                logger.warning("RAG stream cleanup failed (%s)", type(exc).__name__)
            finally:
                release_slot()
                _STREAM_THREADS.release()

    try:
        # bind_context: thread mới không tự kế thừa contextvars (user/feature để tính chi phí).
        threading.Thread(target=bind_context(producer), daemon=True, name="rag-generation").start()
    except BaseException:
        release_slot()
        _STREAM_THREADS.release()
        raise
    answer_parts: list[str] = []
    pending = ""  # phần câu trả lời chưa gửi (nhãn chưa đóng, hoặc câu dở có cụm nguy hiểm)
    released = ""  # phần đã gửi cho client
    checked = 0  # độ dài phần đầu của `released` gồm các câu hoàn chỉnh đã xác nhận an toàn
    try:
        while True:
            kind, payload = await queue.get()
            if kind == "error":
                raise RagGenerationError()
            if kind == "token":
                answer_parts.append(payload)
                pending += payload
                # Không gửi một nhãn 【E#】 trước khi biết nó có thật: giữ lại phần từ ngoặc mở chưa
                # đóng, và kiểm tra mọi nhãn đã đóng trước khi phát phần văn bản đó. Nhãn sai -> dừng
                # ngay, người dùng không bao giờ thấy trích dẫn bịa. Chỉ kiểm phần mới (pending).
                cutoff = _safe_release_point(pending, 0) if include_evidence else len(pending)
                if cutoff <= 0:
                    continue
                candidate = pending[:cutoff]
                if include_evidence and audit_citations(candidate, bundle)["status"] == "invalid":
                    raise RagGenerationError()
                # Bộ lọc đầu ra: câu hoàn chỉnh nguy hiểm -> thay cả câu trả lời; câu dở có cụm nguy
                # hiểm -> giữ lại tới khi câu kết thúc (chưa biết cuối câu có phủ định không).
                blocked, safe_len = stream_check(released[checked:] + candidate)
                if blocked:
                    verdict = screen_answer(released[checked:] + candidate)
                    for event in _blocked_events(bundle, include_evidence, verdict.rules):
                        yield event
                    return
                allowed = safe_len - (len(released) - checked)
                if allowed > 0:
                    piece = candidate[:allowed]
                    yield "token", piece
                    released += piece
                    pending = pending[allowed:]
                    checked += last_sentence_end(released[checked:])
                    if len(released) - checked > _SAFETY_WINDOW:
                        checked = len(released) - _SAFETY_WINDOW // 2
                continue
            if kind == "done":
                text = "".join(answer_parts)
                verdict = screen_answer(text)
                if verdict.blocked:
                    for event in _blocked_events(bundle, include_evidence, verdict.rules):
                        yield event
                    return
                if include_evidence:
                    bundle["citation_audit"] = audit_citations(text, bundle)
                    if bundle["citation_audit"]["status"] == "invalid":
                        raise RagGenerationError()
                if pending:
                    yield "token", pending
                if include_evidence:
                    yield "evidence", bundle
                    await _remember(plan, text, payload, bundle)
                yield kind, payload
                return
    finally:
        # Do not join here: a provider may still be in a synchronous socket read.
        # It keeps its _STREAM_THREADS permit until read/cleanup actually finishes, but the
        # client-facing slot is returned now.
        stopped.set()
        release_slot()


async def answer_rag_once(
    user_id: int,
    question: str,
    history: list[dict[str, Any]] | None = None,
    workspace_id: int | None = None,
    *,
    evidence_out: dict | None = None,
    plan: AnswerPlan | None = None,
    meta_out: dict | None = None,
) -> tuple[str, list[str]]:
    """Trả lời RAG một lần (không stream) — cho Public API và trợ lý ca.

    ``meta_out`` nhận ``tier`` (cache/docs/llm/refused/blocked) và ``llm_called``.
    """
    if plan is not None and not plan.needs_model:
        if evidence_out is not None:
            evidence_out.update(dict(plan.bundle or {}))
        _set_meta(meta_out, plan.tier, False)
        return plan.answer or "", list(plan.sources)
    if plan is not None:
        question = plan.question
        if not plan.with_history:
            history = None
    if plan is not None and plan.chunks is not None:
        chunks = plan.chunks
    else:
        try:
            chunks = await retrieve(user_id, question, workspace_id=workspace_id)
        except Exception as exc:
            # Truy hồi lỗi (embedding/Chroma/BM25 cùng hỏng) phải thành lỗi công khai 503 như lỗi
            # sinh câu trả lời; trước đây nó lọt ra thành 500 trần ở /v1/ask và trợ lý ca.
            logger.warning("RAG retrieval failed (%s)", type(exc).__name__)
            raise RagGenerationError() from exc
        if not chunks:
            if evidence_out is not None:
                bundle = capture_evidence(chunks)
                bundle["citation_audit"] = audit_citations(_NO_DOC_MSG, bundle)
                evidence_out.update(bundle)
            _set_meta(meta_out, TIER_REFUSED, False)
            return _NO_DOC_MSG, []

    bundle = capture_evidence(chunks)
    context = evidence_context(bundle) if evidence_out is not None else format_context(chunks)
    sources = _unique_sources(chunks)
    prompt = build_gemini_prompt(context, question, history)

    loop = asyncio.get_running_loop()

    try:
        text = await loop.run_in_executor(None, bind_context(generate_text), prompt)
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Empty model response")
    except Exception as exc:
        logger.warning("RAG generation failed (%s)", type(exc).__name__)
        raise RagGenerationError() from None
    verdict = screen_answer(text)
    if verdict.blocked:
        record_safety_event("output", "replaced", verdict.rules)
        if evidence_out is not None:
            bundle["citation_audit"] = audit_citations(SAFETY_FALLBACK, bundle)
            evidence_out.update(bundle)
        _set_meta(meta_out, TIER_BLOCKED, True)
        return SAFETY_FALLBACK, []
    if evidence_out is not None:
        bundle["citation_audit"] = audit_citations(text, bundle)
        if bundle["citation_audit"]["status"] == "invalid":
            raise RagGenerationError()
        evidence_out.update(bundle)
        await _remember(plan, text, sources, bundle)
    _set_meta(meta_out, TIER_LLM, True)
    return text, sources
