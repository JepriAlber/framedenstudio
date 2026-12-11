def test_root_redirects_to_studio(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/studio/"


def test_studio_index_served(client):
    r = client.get("/studio/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
