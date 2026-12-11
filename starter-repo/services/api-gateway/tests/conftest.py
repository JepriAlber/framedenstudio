import os
import tempfile

# Harus diset SEBELUM import app.* (engine dibuat saat import).
_TMP_STORAGE = tempfile.mkdtemp(prefix="framedenstudio_test_")
os.environ["STORAGE_DIR"] = _TMP_STORAGE
os.environ.pop("DATABASE_URL", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.models.database import Base, SessionLocal, engine  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
