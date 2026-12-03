"""Routes: conversations CRUD + streaming chat."""

import json
import logging
from contextlib import aclosing

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth.schemas import CurrentUser
from chat import service as chat_service
from chat.schemas import ChatRequest, ConversationCreate, ConversationOut, FeedbackRequest, MessageOut
from config import GEMINI_API_KEY, JUDGE_SAMPLE_RATE, LLM_PROVIDER
from database import get_db
from dependencies import get_current_user
from rag.answer_tiers import BILLABLE_TIERS, TIER_BLOCKED, TIER_LLM, record_answer_tier
from rag.chain import RAG_ERROR_MESSAGE, RagGenerationError, plan_rag_answer, stream_rag_answer
from rag.evidence import public_bundle
from rag.judge import judge_answer

_background_tasks: set = set()


def _schedule_eval(message_id: int, question: str, context: str, answer: str, user_id: int | None = None) -> None:
    """Chấm điểm faithfulness/relevancy chạy nền, không chặn response."""
    import asyncio
    import random

    if random.random() >= JUDGE_SAMPLE_RATE:
        return
    from evals.graders import is_refusal

    # Lời từ chối được judge cho faithfulness 1.0 theo định nghĩa (không bịa): đưa chúng vào trung
    # bình làm KPI "độ bám nguồn" đẹp lên khi hệ thống từ chối nhiều. Không chấm, không tốn tiền.
    if is_refusal(answer):
        return

    async def _run() -> None:
        from fastapi import HTTPException

        from costs.budget import enforce_budget_async
        from database import SessionLocal

        # Judge chạy SAU khi request chat đã trả khoản đặt trước: nó cần khoản riêng, và khi
        # ngân sách đã cạn thì bỏ qua lần chấm (chất lượng đo bằng mẫu, thiếu một mẫu không sao).
        with SessionLocal() as budget_db:
            try:
                reservation = await enforce_budget_async(budget_db, user_id)
            except HTTPException:
                return
        async with reservation:
            result = await judge_answer(question, context, answer)
        if not result:
            return

        db = SessionLocal()
        try:
            chat_service.set_message_eval(db, message_id, result["faithfulness"], result["relevancy"])
        finally:
            db.close()

    task = asyncio.create_task(_run())
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


router = APIRouter(tags=["chat"])


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return chat_service.list_conversations(db, user.id)


@router.post("/conversations", response_model=ConversationOut)
def create_conversation(
    body: ConversationCreate,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conv = chat_service.create_conversation(db, user.id, body.title)

    return ConversationOut.model_validate(conv)


@router.get("/conversations/{conv_id}/messages", response_model=list[MessageOut])
def get_messages(
    conv_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conv = chat_service.get_conversation(db, user.id, conv_id)

    if not conv:
        raise HTTPException(status_code=404, detail="Không tìm thấy hội thoại")

    return [MessageOut(**chat_service.message_to_out(m)) for m in chat_service.get_messages(db, conv_id)]


@router.delete("/conversations/{conv_id}")
def delete_conversation(
    conv_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not chat_service.delete_conversation(db, user.id, conv_id):
        raise HTTPException(status_code=404, detail="Không tìm thấy hội thoại")

    return {"message": "Đã xóa hội thoại"}


@router.post("/conversations/{conv_id}/messages/{message_id}/feedback", response_model=MessageOut)
def submit_feedback(
    conv_id: int,
    message_id: int,
    body: FeedbackRequest,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    msg = chat_service.set_message_feedback(db, user.id, conv_id, message_id, body.rating)
    if not msg:
        raise HTTPException(status_code=404, detail="Không tìm thấy câu trả lời")
    return MessageOut(**chat_service.message_to_out(msg))


@router.post("/chat/{conv_id}")
async def chat_stream(
    conv_id: int,
    body: ChatRequest,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Stream RAG response, lưu user + assistant message vào DB."""

    if LLM_PROVIDER != "ollama" and not GEMINI_API_KEY:
        raise HTTPException(
            status_code=503, detail="Thiếu GEMINI_API_KEY"
        )  # chưa cấu hình: dịch vụ chưa sẵn sàng, không phải lỗi máy chủ

    from saas.limits import enforce_query_quota, release_query_quota

    conv = chat_service.get_conversation(db, user.id, conv_id)

    if not conv:
        raise HTTPException(status_code=404, detail="Không tìm thấy hội thoại")

    from auth import ratelimit
    from costs.budget import BudgetReservation, enforce_budget_async
    from costs.context import set_request_usage

    # Mọi tầng (kể cả cache/trích tài liệu không tốn hạn mức) vẫn bị giới hạn tần suất.
    ratelimit.hit("ask:user", str(user.id))
    history = chat_service.get_history_for_rag(db, conv_id, exclude_last=False)
    set_request_usage(user_id=user.id, feature="chat")  # embedding câu hỏi lúc định tuyến
    try:
        # Định tuyến TRƯỚC khi giữ hạn mức: chỉ tầng "llm" tiêu hạn mức câu hỏi/ngày và ngân sách AI.
        plan = await plan_rag_answer(user.id, body.question, history, source=body.source)
    except RagGenerationError:
        plan = None  # truy hồi lỗi: báo lỗi trong luồng như trước, nhưng không tính hạn mức
    billable = plan is not None and plan.tier in BILLABLE_TIERS
    budget = BudgetReservation()
    reservation = None
    if billable:
        budget = await enforce_budget_async(db, user.id)
        try:
            reservation = enforce_query_quota(db, user.id, user.subscription_plan)
        except Exception:
            await budget.release_async()
            raise
    try:
        chat_service.add_message(db, conv_id, "user", body.question)
    except Exception:
        if reservation is not None:
            release_query_quota(db, reservation)
        await budget.release_async()
        raise

    # Snapshot trước khi đóng session — generator chạy sau khi response bắt đầu

    user_id = user.id

    question = body.question

    source = body.source

    history_snapshot = list(history)

    full_answer: list[str] = []

    sources: list[str] = []
    evidence_bundle: dict = {}

    retrieved_context: list[str] = [""]

    async def event_generator():
        nonlocal sources

        set_request_usage(user_id=user_id, feature="chat")

        try:
            if plan is None:
                raise RagGenerationError()
            tier = plan.tier
            async with aclosing(
                stream_rag_answer(user_id, question, history_snapshot, source, include_evidence=True, plan=plan)
            ) as answer_stream:
                async for kind, payload in answer_stream:
                    if kind == "evidence":
                        evidence_bundle.update(payload)
                    elif kind == "context":
                        retrieved_context[0] = payload  # type: ignore[assignment]

                    elif kind == "token":
                        full_answer.append(payload)  # type: ignore[arg-type]

                        yield f"data: {json.dumps({'token': payload}, ensure_ascii=False)}\n\n"

                    elif kind == "replace":
                        # Bộ lọc đầu ra thay toàn bộ câu trả lời: client thay nội dung đã hiện.
                        full_answer[:] = [payload]  # type: ignore[list-item]
                        tier = TIER_BLOCKED
                        yield f"data: {json.dumps({'replace': payload}, ensure_ascii=False)}\n\n"

                    elif kind == "done":
                        sources = payload  # type: ignore[assignment]

                        answer_text = "".join(full_answer)

                        from database import SessionLocal

                        db_save = SessionLocal()

                        try:
                            saved = chat_service.add_message(
                                db_save,
                                conv_id,
                                "assistant",
                                answer_text,
                                sources,
                                **({"evidence": evidence_bundle} if evidence_bundle else {}),
                                answer_tier=tier,
                                llm_called=plan.needs_model,
                            )

                            saved_id = saved.id

                        finally:
                            db_save.close()

                        record_answer_tier("chat", tier)
                        # Chỉ chấm câu trả lời AI vừa sinh: câu từ chối/không có context sẽ được judge cho
                        # faithfulness=1.0 (lệch trung bình); câu lấy từ cache/tài liệu thì chấm lại là phí.
                        if tier == TIER_LLM and answer_text.strip() and str(retrieved_context[0] or "").strip():
                            _schedule_eval(saved_id, question, retrieved_context[0], answer_text, user_id)

                        yield f"data: {json.dumps({'done': True, 'sources': sources, 'message_id': saved_id, **public_bundle(evidence_bundle), 'answer_tier': tier}, ensure_ascii=False)}\n\n"

                        return

        except Exception as exc:
            logging.getLogger(__name__).warning("RAG request failed (%s)", type(exc).__name__)
            yield f"data: {json.dumps({'error': RAG_ERROR_MESSAGE, 'code': 'rag_unavailable'}, ensure_ascii=False)}\n\n"

            return

        finally:
            # Chi phí thật đã được ghi khi stream kết thúc: trả lại khoản đặt trước.
            await budget.release_async()

    from costs.budget import budgeted_stream

    return budgeted_stream(
        event_generator(),
        budget,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/conversations/{conv_id}/messages/{message_id}/evidence/{reference_id}")
def get_message_evidence(
    conv_id: int,
    message_id: int,
    reference_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from chat.models import Message
    from rag.evidence import evidence_status, read_bundle

    if not chat_service.get_conversation(db, user.id, conv_id):
        raise HTTPException(status_code=404, detail="Không tìm thấy hội thoại")
    message = db.query(Message).filter_by(id=message_id, conversation_id=conv_id, role="assistant").first()
    if message is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy bằng chứng")
    bundle = read_bundle(message.evidence_json)
    item = next((item for item in bundle["evidence"] if item["reference_id"] == reference_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy bằng chứng")
    from fastapi.responses import JSONResponse

    return JSONResponse(
        {"evidence": item, "document_status": evidence_status(bundle, f"user_{user.id}")},
        headers={"Cache-Control": "no-store"},
    )
