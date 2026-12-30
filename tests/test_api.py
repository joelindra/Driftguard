import hashlib
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.benchmark import run_benchmark


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv("DRIFTGUARD_API_TOKEN", raising=False)
    monkeypatch.delenv("DRIFTGUARD_ENV", raising=False)
    return create_app(str(tmp_path / "api.sqlite3"), start_worker=False)


def test_api_lifecycle_download_and_input_validation(app):
    with TestClient(app) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        assert client.get("/api/incidents/missing").status_code == 404
        assert client.post("/api/incidents", json={"scenario": "arbitrary_sql", "idempotency_key": "test-1234"}).status_code == 422
        response = client.post("/api/incidents", json={"scenario": "schema_drift", "idempotency_key": "api-test-1234"})
        assert response.status_code == 201
        incident_id = response.json()["id"]
        app.state.engine.drain()
        detail = client.get(f"/api/incidents/{incident_id}").json()
        assert detail["status"] == "recovered"
        archive = client.get(f"/api/incidents/{incident_id}/evidence")
        assert archive.status_code == 200
        assert archive.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(archive.content)) as bundle:
            manifest = json.loads(bundle.read("manifest.json"))
            for name, checksum in manifest["files"].items():
                assert hashlib.sha256(bundle.read(name)).hexdigest() == checksum
            assert json.loads(bundle.read("candidates-and-validation.json"))[0]["status"] == "rejected"
        assert client.post(f"/api/incidents/{incident_id}/resume").status_code == 409
        assert client.post(f"/api/incidents/{incident_id}/replay").json()["replays"] == 1
        assert client.post(f"/api/incidents/{incident_id}/rollback").json()["status"] == "rolled_back"


def test_origin_boundary_and_auth(tmp_path, monkeypatch):
    monkeypatch.setenv("DRIFTGUARD_API_TOKEN", "a-long-test-token-with-24-characters")
    monkeypatch.setenv("DRIFTGUARD_ENV", "production")
    app = create_app(str(tmp_path / "auth.sqlite3"), start_worker=False)
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/overview").status_code == 401
        headers = {"Authorization": "Bearer a-long-test-token-with-24-characters"}
        assert client.get("/api/overview", headers=headers).status_code == 200
        assert client.post("/api/benchmark", headers={**headers, "Origin": "https://evil.example"}).status_code == 403


def test_production_requires_token(tmp_path, monkeypatch):
    monkeypatch.setenv("DRIFTGUARD_ENV", "production")
    monkeypatch.delenv("DRIFTGUARD_API_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="Production requires"):
        create_app(str(tmp_path / "prod.sqlite3"), start_worker=False)


def test_unconfigured_model_mode_rejected(app, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    with TestClient(app) as client:
        response = client.post("/api/incidents", json={"scenario": "unit_drift", "mode": "openai", "idempotency_key": "no-model"})
        assert response.status_code == 422


def test_benchmark_measures_three_decisions_and_resilience():
    report = run_benchmark()
    assert report["summary"]["correct_decisions"] == 3
    assert report["summary"]["wrong_candidates_accepted"] == 0
    assert report["summary"]["rejected_candidates"] == 3
    assert all(r["passed"] for r in report["resilience"])
    assert not any(r["naive"]["correct"] for r in report["cases"])
