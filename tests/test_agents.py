import json

import httpx
import pytest

from backend.agents import model_proposal
from backend.domain import fixture
from backend.engine import Engine
from backend.store import Store


def mock_client(monkeypatch, reply, capture):
    def transport(request):
        capture.append(json.loads(request.content))
        return httpx.Response(200, json=reply)
    original = httpx.Client
    monkeypatch.setattr("backend.agents.httpx.Client", lambda **kwargs: original(transport=httpx.MockTransport(transport), **kwargs))
    monkeypatch.setenv("OPENAI_API_KEY", "test-secret-not-in-evidence")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")


def response(proposal, status="completed"):
    return {"status": status, "output": [{"content": [{"type": "output_text", "text": json.dumps(proposal)}]}],
            "usage": {"input_tokens": 120, "output_tokens": 40}}


def test_model_receives_sources_not_acceptance_ledger(monkeypatch):
    capture = []
    proposal = {"name": "Version-aware mapping", "rationale": "Documented per-version units", "field": "amount", "unit": "versioned", "missing": "reject"}
    mock_client(monkeypatch, response(proposal), capture)
    monkeypatch.setenv("OPENAI_INPUT_USD_PER_MILLION", "1.00")
    monkeypatch.setenv("OPENAI_OUTPUT_USD_PER_MILLION", "2.00")
    sample = fixture("unit_drift", "MODEL")
    candidate, usage = model_proposal("unit_drift", sample["evidence"], sample["raw"][:12])
    assert candidate["origin"] == "openai"
    assert candidate["patch"]["unit"] == "versioned"
    assert usage["input_tokens"] == 120
    assert usage["estimated_cost_usd"] == pytest.approx(0.0002)
    sent = json.loads(capture[0]["input"])
    assert set(sent) == {"scenario", "evidence", "sample"}
    assert "ledger" not in capture[0]["input"]
    assert "test-secret" not in json.dumps(capture[0])
    assert capture[0]["store"] is False
    assert capture[0]["text"]["format"]["strict"] is True


def test_wrong_model_proposal_cannot_bypass_acceptance(tmp_path, monkeypatch):
    proposal = {"name": "Wrong unit", "rationale": "Unsupported blanket conversion", "field": "amount", "unit": "major", "missing": "zero"}
    mock_client(monkeypatch, response(proposal), [])
    engine = Engine(Store(str(tmp_path / "model.sqlite3")))
    incident = engine.create("unit_drift", "model-wrong-patch", mode="openai")
    engine.drain()
    result = engine.store.incident(incident["id"])
    model = next(c for c in result["candidates"] if c["origin"] == "openai")
    assert model["status"] == "rejected"
    assert result["selected_candidate"] == "PATCH-02"
    assert result["status"] == "recovered"


@pytest.mark.parametrize("reply", [
    {"status": "incomplete", "output": []},
    {"status": "completed", "output": [{"content": [{"type": "refusal", "refusal": "Cannot comply"}]}]},
    response({"name": "Unsafe", "rationale": "Unrestricted SQL", "field": "DROP TABLE settings", "unit": "minor", "missing": "reject"}),
])
def test_refusal_incomplete_and_non_allowlisted_mapping_fail(monkeypatch, reply):
    mock_client(monkeypatch, reply, [])
    with pytest.raises(ValueError):
        model_proposal("unit_drift", [], [])
