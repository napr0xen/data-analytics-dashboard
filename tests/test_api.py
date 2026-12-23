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
    assert page.headers["cache-control"] == "no-cache"
    assert client.get("/static/vendor/echarts.min.js").status_code == 200


def test_token(workspace, monkeypatch):
    monkeypatch.setenv("DATALENS_TOKEN", "test-token-for-pytest")
    client = TestClient(create_app(workspace))
    assert client.get("/api/datasets").status_code == 401
    assert client.get("/api/datasets", headers={"Authorization": "Bearer test-token-for-pytest"}).status_code == 200


def test_report_download(client, sample_csv):
    upload(client, sample_csv)
    run = client.post("/api/tools/overview", json={"dataset": "sales"}, headers=H).json()
    out = client.post("/api/report", json={"analysis_ids": [run["id"]], "format": "md"}, headers=H)
    assert out.status_code == 200 and "attachment" in out.headers["content-disposition"]


def test_body_limit_counts_received_bytes(client, monkeypatch):
    monkeypatch.setattr("datalens.api.MAX_BYTES", 0)

    def chunks():  # chunked encoding: no Content-Length at all
        yield b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\n\r\n'
        for _ in range(30):
            yield b"1\n" * 50_000
        yield b"\r\n--x--\r\n"

    headers = {**H, "Content-Type": "multipart/form-data; boundary=x"}
    assert client.post("/api/datasets", content=chunks(), headers=headers).status_code == 413
    big = {"question": "a" * 1_100_000}
    assert client.post("/api/ask", json=big, headers=H).status_code == 413


def test_trend_preview_is_not_recorded(client, sample_csv):
    upload(client, sample_csv)
    out = client.get("/api/datasets/sales/trend").json()
    assert out["value"] == "revenue" and out["trend"]["chart"]["type"] == "line"
    assert client.get("/api/datasets/sales/trend?value=units").json()["value"] == "units"
    assert client.get("/api/datasets/sales/trend?value=nope").status_code == 400
    assert client.get("/api/analyses").json() == []
    client.post("/api/datasets", files={"file": ("n.csv", b"a,b\nx,1\n")}, headers=H)
    assert client.get("/api/datasets/n/trend").json() == {"trend": None}
