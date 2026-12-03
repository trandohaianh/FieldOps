"""Dùng chung cho mọi test: bộ đếm rate-limit không rò giữa các test; không test nào truy hồi thật."""

import pytest


@pytest.fixture(autouse=True)
def _no_real_retrieval(monkeypatch):
    """Không test nào được chạm kho Chroma thật (data/) hay gọi embedding thật qua chuỗi RAG.

    Bộ định tuyến câu trả lời truy hồi TRƯỚC khi quyết định có gọi AI hay không; test nào quên
    giả lập thì báo lỗi rõ ràng thay vì lặng lẽ gọi API trả phí bằng khoá trong .env.
    """
    import rag.chain as chain

    async def forbidden(*_args, **_kwargs):
        raise AssertionError("Test gọi retrieval thật: hãy giả lập rag.chain.retrieve hoặc plan_rag_answer")

    monkeypatch.setattr(chain, "retrieve", forbidden)


@pytest.fixture(autouse=True)
def _reset_auth_rate_limits():
    from auth import ratelimit

    ratelimit.reset()
    yield
    ratelimit.reset()
