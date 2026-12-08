"""Dùng chung cho mọi test: dữ liệu chạy nằm trong thư mục tạm; bộ đếm rate-limit không rò giữa các
test; không test nào truy hồi thật."""

import atexit
import os
import shutil
import sys
import tempfile

import pytest

# Cô lập data/ (sửa 08/12/2026): config.py đọc DATA_DIR/DATABASE_URL đúng một lần lúc import, nên phải
# đặt TRƯỚC khi bất kỳ test nào import app. Trước đây test gọi recorder.record_usage không trỏ DB riêng
# đã ghi dòng chi phí AI giả vào data/app.db của máy dev. Tiến trình con do test mở thừa hưởng os.environ.
_TEST_DATA_DIR = tempfile.mkdtemp(prefix="fieldops-test-data-")
os.environ["DATA_DIR"] = _TEST_DATA_DIR
for _name in ("DATABASE_URL", "BACKUP_DIR"):  # giá trị của shell không được trỏ test ra DB/thư mục thật
    os.environ.pop(_name, None)

import config as _app_config  # noqa: E402  (phải sau khi đặt biến môi trường)

if os.path.realpath(_app_config.DATA_ROOT) != os.path.realpath(_TEST_DATA_DIR) or not (
    _app_config.DATABASE_URL.startswith(f"sqlite:///{_app_config.DATA_ROOT}")
):
    # .env ở gốc nạp với override=True: nếu ai đó thêm DATA_DIR/DATABASE_URL vào đó thì dừng hẳn.
    raise pytest.UsageError("Test phải chạy trên DATA_DIR tạm; hãy bỏ DATA_DIR/DATABASE_URL khỏi .env")


def _remove_test_data_dir() -> None:
    # Windows giữ khoá tệp SQLite khi pool còn kết nối: đóng engine trước rồi mới xoá thư mục tạm.
    database = sys.modules.get("database")
    if database is not None:
        database.engine.dispose()
    shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)


atexit.register(_remove_test_data_dir)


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
