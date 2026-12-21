def test_root_redirects_to_studio(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/studio/"


def test_studio_index_served(client):
    r = client.get("/studio/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]


def test_studio_assets_force_revalidation(client):
    for path in ("/studio/", "/studio/app.js", "/studio/styles.css"):
        r = client.get(path)
        assert r.status_code == 200
        assert r.headers["cache-control"] == "no-cache"  # browser selalu cek ETag, tidak memakai UI lama


def test_studio_conditional_request_still_returns_304(client):
    etag = client.get("/studio/app.js").headers["etag"]
    assert client.get("/studio/app.js", headers={"If-None-Match": etag}).status_code == 304
