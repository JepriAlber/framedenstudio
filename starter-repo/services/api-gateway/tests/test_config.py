import pytest

from app.core.config import STORAGE_DIR, resolve_storage_path


def test_resolve_inside_storage():
    p = resolve_storage_path("a/b.wav")
    assert STORAGE_DIR in p.parents


def test_resolve_rejects_traversal():
    with pytest.raises(ValueError):
        resolve_storage_path("../x")


def test_database_file_in_storage_dir():
    from app.models.database import engine

    assert engine.url.database.replace("\\", "/") == (STORAGE_DIR / "framedenstudio.db").as_posix()
