"""Chạy pytest không được ghi vào data/ thật của máy dev (sửa 08/12/2026).

Trước đây conftest không cô lập DATA_DIR: test gọi recorder.record_usage mà không trỏ sang DB riêng
(vd. test_thinking_tokens_are_billed_as_output) ghi thẳng vào data/app.db, mỗi lượt chạy thêm một dòng
chi phí AI giả 2,8 USD và 12 dòng gọi mô hình giả. Ngân sách AI trên máy dev bị sai và job kiểm
chất lượng dữ liệu báo warn. Các test này khoá lại ranh giới đó.
"""

import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import config

REPO_DATA = (Path(config.ROOT_DIR) / "data").resolve()
BACKEND = Path(config.BACKEND_DIR)


def _inside(path, root) -> bool:
    path, root = Path(path).resolve(), Path(root).resolve()
    return path == root or root in path.parents


def _fingerprint(path: Path):
    """sha256 + mtime của tệp và các tệp WAL/SHM đi kèm (None nếu chưa có, vd. trên CI)."""
    result = {}
    for candidate in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        if candidate.exists():
            result[candidate.name] = (hashlib.sha256(candidate.read_bytes()).hexdigest(), candidate.stat().st_mtime_ns)
    return result


def test_data_dir_points_to_a_temp_folder_not_the_repo_data_folder():
    root = Path(config.DATA_ROOT)
    assert not _inside(root, REPO_DATA)
    assert _inside(root, tempfile.gettempdir())
    for path in (config.DATABASE_PATH, config.CHROMA_DIR, config.UPLOAD_DIR, config.FIELD_PHOTO_DIR):
        assert _inside(path, root), path
    assert config.DATABASE_URL == f"sqlite:///{config.DATABASE_PATH}"


def test_shared_database_engine_uses_the_temp_database():
    import database

    assert Path(database.engine.url.database).resolve() == Path(config.DATABASE_PATH).resolve()
    assert not _inside(database.engine.url.database, REPO_DATA)


def test_cost_recording_without_override_lands_in_temp_db_and_leaves_real_app_db_untouched():
    import database
    from costs import recorder
    from costs.models import LlmUsageEvent

    # Kiểm ranh giới TRƯỚC khi ghi: nếu chưa cô lập thì test hỏng mà không chạm DB thật.
    assert not _inside(database.engine.url.database, REPO_DATA)
    real_db = REPO_DATA / "app.db"
    before = _fingerprint(real_db)

    recorder.set_session_factory(None)  # đúng đường mặc định: database.SessionLocal
    database.Base.metadata.create_all(database.engine, tables=[LlmUsageEvent.__table__])
    with database.SessionLocal() as db:
        count_before = db.query(LlmUsageEvent).count()
    recorder.record_usage(provider="gemini", model="gemini-2.5-flash", input_tokens=10, output_tokens=5)
    with database.SessionLocal() as db:
        assert db.query(LlmUsageEvent).count() == count_before + 1

    assert _fingerprint(real_db) == before


def test_subprocesses_started_by_tests_inherit_the_temp_data_dir():
    out = subprocess.run(
        [sys.executable, "-B", "-c", "import config; print(config.DATA_ROOT); print(config.DATABASE_URL)"],
        cwd=BACKEND,
        env={**os.environ, "PYTHONPATH": str(BACKEND)},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert Path(out[0]).resolve() == Path(config.DATA_ROOT).resolve()
    assert out[1] == config.DATABASE_URL
