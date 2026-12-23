"""Check the dashboard routes and middleware with the real matching worker."""
import pytest
from fastapi.testclient import TestClient

from api import main


@pytest.fixture
def client():
    with TestClient(main.app, base_url="http://127.0.0.1:8000") as session:
        yield session


def test_health_and_openapi(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.headers["cache-control"] == "no-store"
    assert health.json()["mode"] == "simulation"
    assert health.json()["engine"] == "online"

    schema = client.get("/openapi.json").json()
    assert schema["info"]["version"] == health.json()["version"]
    for path in ("/api/health", "/api/market", "/api/research"):
        assert schema["paths"][path]["get"]["operationId"]
    assert schema["paths"]["/api/market/control"]["post"]["requestBody"]["required"]
    for path, routes in schema["paths"].items():
        if path.startswith("/api/"):
            for operation in routes.values():
                responses = operation["responses"]
                success = responses.get("200") or responses["201"]
                assert success["content"]["application/json"]["schema"]


def test_dashboard_with_and_without_frontend_build(client, monkeypatch, tmp_path):
    index = main.DIST / "index.html"
    if index.is_file():
        page = client.get("/")
        assert page.status_code == 200
        assert page.headers["content-type"].startswith("text/html")
        assert page.content == index.read_bytes()

    monkeypatch.setattr(main, "DIST", tmp_path)
    missing = client.get("/")
    assert missing.status_code == 503
    assert "python run.py dashboard" in missing.json()["detail"]
    assert client.get(missing.json()["docs"]).status_code == 200


def test_cross_origin_control_cannot_resume_paused_market(client):
    path = "/api/market/control"
    local = {"Origin": "http://127.0.0.1:8000"}
    assert client.post(path, json={"action": "pause"}, headers=local).status_code == 200
    for origin in ("https://example.org", "http://127.0.0.1:9000", "null"):
        response = client.post(path, json={"action": "resume"}, headers={"Origin": origin})
        assert response.status_code == 403
    assert client.get("/api/market").json()["running"] is False
