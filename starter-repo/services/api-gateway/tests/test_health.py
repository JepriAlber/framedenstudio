def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_parse_script_preview(client):
    r = client.post("/api/v1/utils/parse-script", json={"raw_script": "Halo dunia. Apa kabar?"})
    assert r.status_code == 200
    assert r.json()["total_blocks"] == 2
