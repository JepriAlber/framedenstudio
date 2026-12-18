import fakeredis
import pytest

from app.core import queue as q
from app.main import app


@pytest.fixture
def r(client):
    fake = fakeredis.FakeRedis(decode_responses=True)
    app.dependency_overrides[q.get_redis] = lambda: fake
    yield fake
    app.dependency_overrides.pop(q.get_redis, None)


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_parse_script_preview(client):
    r = client.post("/api/v1/utils/parse-script", json={"raw_script": "Halo dunia. Apa kabar?"})
    assert r.status_code == 200
    assert r.json()["total_blocks"] == 2


def test_worker_status_offline_when_no_announcement(client, r):
    assert client.get("/api/v1/system/worker").json() == {"online": False, "backend": None, "redis": True}


def test_worker_status_reports_backend(client, r):
    import json

    r.set("worker:tts:info", json.dumps({"backend": "mock"}), ex=30)
    assert client.get("/api/v1/system/worker").json() == {"online": True, "backend": "mock", "redis": True}
    r.set("worker:tts:info", "{rusak")
    assert client.get("/api/v1/system/worker").json()["online"] is False


def test_worker_status_when_redis_down(client):
    import redis as redis_lib

    from app.core.queue import get_redis
    from app.main import app

    class Down:
        def get(self, *a):
            raise redis_lib.exceptions.ConnectionError("mati")

    app.dependency_overrides[get_redis] = lambda: Down()
    try:
        assert client.get("/api/v1/system/worker").json() == {"online": False, "backend": None, "redis": False}
    finally:
        app.dependency_overrides.pop(get_redis, None)
