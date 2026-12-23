import pytest
from fastapi.testclient import TestClient

from datalens.api import create_app

H = {"X-DataLens": "1"}


@pytest.fixture
def client(workspace, monkeypatch):
    monkeypatch.setenv("DATALENS_PROVIDER", "offline")
    monkeypatch.delenv("DATALENS_TOKEN", raising=False)
    return TestClient(create_app(workspace))


def upload(client, sample_csv, name="sales.csv"):
    return client.post("/api/datasets", files={"file": (name, sample_csv.read_bytes())}, headers=H)


def test_end_to_end(client, sample_csv):
    assert upload(client, sample_csv).json()[0]["rows"] == 2924
    assert client.get("/api/datasets/sales/profile").json()["rows"] == 2924
    reply = client.post("/api/ask", json={"question": "Why did revenue fall in November 2025?"}, headers=H).json()
    assert "East" in reply["answer"]
    analysis = reply["analyses"][0]["id"]
    assert client.post(f"/api/analyses/{analysis}/replay", headers=H).json()["reproduced"]
    assert client.get("/api/analyses").json()[0]["id"] == analysis
    assert len(client.get("/api/messages").json()) == 2
    assert client.delete("/api/datasets/sales", headers=H).status_code == 200


def test_errors_are_clean(client, sample_csv):
    assert upload(client, sample_csv, "../../evil.exe").status_code == 400
    assert client.get("/api/datasets/nope/profile").status_code == 404
    assert client.post("/api/tools/sql", json={"sql": "drop table x"}, headers=H).status_code == 400
    assert client.post("/api/ask", json={"question": "hi"}, headers=H).status_code == 400


def test_cross_site_and_rebinding_are_blocked(client, workspace):
    assert client.post("/api/ask", json={"question": "x"}).status_code == 403
    assert client.get("/api/datasets", headers={"Host": "evil.example"}).status_code == 400
    page = client.get("/")
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert client.get("/static/vendor/echarts.min.js").status_code == 200


def test_token(workspace, monkeypatch):
    monkeypatch.setenv("DATALENS_TOKEN", "test-token-for-pytest")
    client = TestClient(create_app(workspace))
    assert client.get("/api/datasets").status_code == 401
    assert client.get("/api/datasets", headers={"Authorization": "Bearer test-token-for-pytest"}).status_code == 200
