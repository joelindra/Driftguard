import hashlib
import io
import json
import random
import sqlite3
import subprocess
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import team
from backend.app import create_app
from backend.contracts import Batch, Declaration, Ledger
from backend.engine import Conflict
from backend.operations import Operations
from backend.store import Store, now


def inputs(
    n=1, feed="market", versions=("pre", "post"), paths=("price", "money.net"), values=(75000, 540, -20, 1)
):
    batch = {
        "feed": feed,
        "batch_id": f"batch-{n}",
        "source": "vendor deliveries",
        "observed_at": now(),
        "rows": [],
        "synthetic": True,
    }
    ledger = {"source": "processor settlement", "rows": []}
    doc = {
        "feed": feed,
        "reference": "vendor amendment 8",
        "statement": "Use cents for the new column. Older events retain dollars.",
        "effective_from": "2000-01-01T00:00:00Z",
        "effective_until": "2099-01-01T00:00:00Z",
        "rules": [
            {"version": v, "field": f, "unit": u} for v, f, u in zip(versions, paths, ["major", "minor"])
        ],
    }
    for i, cents in enumerate(values):
        base = {"transaction_id": f"x{n}-{i}", "merchant": f"Shop{i % 3}", "currency": "USD"}
        row = dict(base, schema_version=versions[i % 2])
        current = row
        *path, field = paths[i % 2].split(".")
        for k in path:
            current = current.setdefault(k, {})
        current[field] = str(cents) if i % 2 else f"{cents / 100:.2f}"
        batch["rows"].append(row)
        ledger["rows"].append(
            dict(
                base,
                amount_cents=cents,
                commission_cents=(1 if cents >= 0 else -1) * ((abs(cents) * 3 + 20) // 40),
            )
        )
    batch["rows"].append(batch["rows"][-1].copy())
    return batch, ledger, doc


@pytest.fixture
def ops(tmp_path, monkeypatch):
    for key in ("DRIFTGUARD_ACCOUNTS", "DRIFTGUARD_API_TOKEN", "DRIFTGUARD_ENV", "DRIFTGUARD_INBOX"):
        monkeypatch.delenv(key, raising=False)
    return Operations(Store(str(tmp_path / "db.sqlite3")))


def drain(ops):
    for _ in range(35):
        if not ops.tick():
            return
    raise AssertionError("Non-converging worker")


def submit(ops, data, declare=True):
    b, l, d = data
    k = ops.submit(Batch(**b), "vendor")
    if declare:
        ops.attach(k, Declaration(**d), "reviewer")
    ops.attach(k, Ledger(**l), "processor")
    drain(ops)
    return k


def approve(ops, key):
    assert ops.detail(key)["status"] == "review", ops.detail(key).get("error")
    ops.action(key, "approve", "reviewer", "Checked source", ops.detail(key)["review_id"])
    drain(ops)
    return ops.detail(key)


def test_revision_probe_reuse_and_rollback(ops):
    first = inputs()
    key = submit(ops, first)
    assert ops.overview()["feeds"][0]["dashboard"] == []
    result = approve(ops, key)
    assert result["status"] == "published"
    assert [p["result"]["passed"] for p in result["attempts"]] == [False, True]
    assert result["attempts"][1]["feedback"]["probe_counterexamples"]
    assert result["postcheck"]["transactions"] == 4
    assert ops.submit(Batch(**first[0]), "vendor") == key
    ops.action(key, "replay", "operator")
    assert ops.detail(key)["replay"]["new_rows"] == 0
    after = Operations(Store(ops.store.path))
    second = submit(after, inputs(2), False)
    follow = after.detail(second)
    assert follow["status"] == "published" and follow["reused"] and not follow["trace"]
    assert follow["postcheck"]["transactions"] == 8
    with pytest.raises(Conflict):
        ops.action(key, "rollback", "reviewer")
    ops.action(second, "rollback", "reviewer")
    assert ops.detail(key)["active"]
    ops.action(key, "rollback", "reviewer")
    assert ops.overview()["feeds"][0]["mapping"] is None
    assert ops.overview()["feeds"][0]["dashboard"] == []


def test_field_and_unit_change_then_restore_mapping(ops):
    a = submit(ops, inputs())
    approve(ops, a)
    first = ops.overview()["feeds"][0]["mapping"]
    b = submit(ops, inputs(2, paths=("total.value", "settled")))
    approve(ops, b)
    assert ops.overview()["feeds"][0]["mapping"] != first
    ops.action(b, "rollback", "admin")
    assert ops.overview()["feeds"][0]["mapping"] == first


def test_missing_expired_and_wrong_evidence(ops):
    batch, ledger, doc = inputs()
    k = submit(ops, (batch, ledger, doc), False)
    assert ops.detail(k)["status"] == "held"
    for changed in (
        {"feed": "other"},
        {"effective_until": "2001-01-01T00:00:00Z"},
        {"rules": doc["rules"][:1]},
    ):
        with pytest.raises(Conflict):
            ops.attach(k, Declaration(**(doc | changed)), "reviewer")
    bad = json.loads(json.dumps(doc))
    bad["rules"][0]["unit"] = "minor"
    ops.attach(k, Declaration(**bad), "reviewer")
    drain(ops)
    assert ops.detail(k)["status"] == "held"
    ops.attach(k, Declaration(**doc), "reviewer")
    drain(ops)
    assert approve(ops, k)["status"] == "published"
    assert len(ops.detail(k, True)["reference_history"]) == 3


def test_prevent_duplicate_across_batches_and_feed_contamination(ops):
    batch, ledger, doc = inputs()
    k = submit(ops, (batch, ledger, doc))
    approve(ops, k)
    with pytest.raises(Conflict):
        ops.submit(Batch(**(batch | {"synthetic": False, "batch_id": "different"})), "admin")
    k2 = submit(ops, (batch | {"batch_id": "different"}, ledger, doc), False)
    assert ops.detail(k2)["status"] == "held"
    assert ops.detail(k)["active"]
    with pytest.raises(Conflict):
        ops.submit(Batch(**(batch | {"source": "replacement"})), "vendor")


def test_reviewer_cannot_bypass_failed_settlement_or_tampered_stage(ops):
    batch, ledger, doc = inputs()
    bad = json.loads(json.dumps(ledger))
    bad["rows"][0]["amount_cents"] += 1
    bad["rows"][1]["amount_cents"] -= 1
    k = submit(ops, (batch, bad, doc))
    assert ops.detail(k)["status"] == "held"
    with pytest.raises(Conflict):
        ops.action(k, "approve", "reviewer")
    ops.attach(k, Ledger(**ledger), "processor")
    drain(ops)
    with pytest.raises(Conflict):
        ops.action(k, "approve", "reviewer", "checked", "old-hash")
    with ops.store.connection(True) as db:
        db.execute("UPDATE stage_import SET amount_cents=0")
    assert approve(ops, k)["status"] == "held"
    assert not ops.overview()["feeds"][0]["active"]


def test_view_regression_blocks_release(ops):
    with ops.store.connection(True) as db:
        db.execute("DROP VIEW feed_revenue")
        db.execute("""CREATE VIEW feed_revenue AS SELECT feed,merchant,currency,
                   SUM(amount_cents)+1 revenue_cents,COUNT(*) transactions FROM feed_transactions GROUP BY feed,merchant,currency""")
    result = approve(ops, submit(ops, inputs()))
    assert result["status"] == "held"
    assert not ops.overview()["feeds"][0]["dashboard"]


def test_concurrent_rebase_invalidates_stale_approval(ops):
    keys = [submit(ops, inputs(i)) for i in range(2)]
    for k in keys:
        ops.action(k, "approve", "reviewer", "Checked evidence", ops.detail(k)["review_id"])
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: drain(ops), range(2)))
    drain(ops)
    for k in keys:
        if ops.detail(k)["status"] == "review":
            approve(ops, k)
    assert all(ops.detail(k)["status"] == "published" for k in keys)
    assert sum(r["transactions"] for r in ops.overview()["feeds"][0]["dashboard"]) == 8


def test_inbox_restart_stale_and_invalid_json(ops, tmp_path, monkeypatch):
    batch, ledger, doc = inputs()
    batch["observed_at"] = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    monkeypatch.setenv("DRIFTGUARD_INBOX", str(tmp_path))
    for name, value in [("batch", batch), ("ledger", ledger), ("declaration", doc)]:
        directory = tmp_path / name
        directory.mkdir()
        data = (
            value
            if name == "batch"
            else {"feed": batch["feed"], "batch_id": batch["batch_id"], "data": value}
        )
        (directory / "one.json").write_text(json.dumps(data))
    (tmp_path / "batch" / "invalid.json").write_text("{")
    ops.watch()
    ops.watch()
    drain(ops)
    view = ops.overview()
    assert len(view["runs"]) == 1 and view["worker"]["online"]
    assert len(view["issues"]) == 2 and view["feeds"][0]["stale"]
    assert "Stale delivery" in ops.detail(view["runs"][0]["id"])["alerts"]


def test_permissions_export_and_immutable_trail(tmp_path, monkeypatch):
    accounts = {
        role: {"role": role, "token": role * 4} for role in ["viewer", "operator", "settlement", "reviewer"]
    }
    monkeypatch.setenv("DRIFTGUARD_ACCOUNTS", json.dumps(accounts))
    monkeypatch.delenv("DRIFTGUARD_API_TOKEN", raising=False)
    app = create_app(str(tmp_path / "api.db"), False)

    def headers(role):
        return {"Authorization": "Bearer " + accounts[role]["token"]}

    with TestClient(app) as client:
        batch, ledger, doc = inputs()
        assert client.post("/api/feeds/batches", headers=headers("viewer"), json=batch).status_code == 403
        k = client.post("/api/feeds/batches", headers=headers("operator"), json=batch).json()["id"]
        path = f"/api/feeds/{k}"
        assert client.post(path + "/ledger", headers=headers("operator"), json=ledger).status_code == 403
        assert client.post(path + "/declaration", headers=headers("reviewer"), json=doc).status_code == 200
        assert client.post(path + "/ledger", headers=headers("settlement"), json=ledger).status_code == 200
        drain(app.state.ops)
        review = client.get(path, headers=headers("reviewer")).json()
        body = {"review_id": review["review_id"], "note": "evidence verified"}
        assert (
            client.post(path + "/actions/approve", headers=headers("operator"), json=body).status_code == 403
        )
        assert (
            client.post(path + "/actions/approve", headers=headers("reviewer"), json=body).status_code == 200
        )
        drain(app.state.ops)
        assert client.get(path + "/evidence", headers=headers("viewer")).status_code == 403
        archive = client.get(path + "/evidence", headers=headers("reviewer"))
        with zipfile.ZipFile(io.BytesIO(archive.content)) as bundle:
            for name, sha in json.loads(bundle.read("manifest.json"))["checksums"].items():
                assert hashlib.sha256(bundle.read(name)).hexdigest() == sha
            assert len(json.loads(bundle.read("published.json"))) == 4
        with pytest.raises(sqlite3.IntegrityError), app.state.store.connection(True) as db:
            db.execute("DELETE FROM references_in")


def test_all_four_model_roles_revise_without_ledger_or_identifiers(ops, monkeypatch):
    requests = []
    monkeypatch.setenv("OPENAI_MODEL", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "mock-secret")

    def fake(url, headers, json, timeout):
        import json as codec

        role = json["text"]["format"]["name"]
        assert (
            "Shop" not in json["input"] and "x1-" not in json["input"] and "mock-secret" not in json["input"]
        )
        assert "amount_cents" not in json["input"] or "probe_counterexamples" in json["input"]
        requests.append(role)
        result = team.local(role, codec.loads(json["input"]))
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "status": "completed",
                "usage": {"input_tokens": 120, "output_tokens": 50},
                "output": [{"content": [{"type": "output_text", "text": result.model_dump_json()}]}],
            },
        )

    monkeypatch.setattr(team.httpx, "post", fake)
    data = inputs()
    data[0]["mode"] = "openai"
    result = approve(ops, submit(ops, data))
    assert requests == ["investigator", "repair", "challenger", "repair", "challenger", "planner"]
    assert result["status"] == "published" and result["usage"]["input_tokens"] == 720


@pytest.mark.parametrize("seed", [137, 143, 733])
def test_unlabelled_variations(ops, seed):
    rng = random.Random(seed)
    data = inputs(
        seed,
        versions=(f"v{seed}", f"b{seed}"),
        paths=(f"invoice.p{seed}", f"amt_{seed}"),
        values=[rng.randint(-1_000_000, 1_000_000) for _ in range(25)],
    )
    assert approve(ops, submit(ops, data))["postcheck"]["transactions"] == 25


def test_atomic_evidence_update_invalidates_prior_review(ops):
    batch, ledger, doc = inputs()
    k = submit(ops, (batch, ledger, doc))
    old = ops.detail(k)["review_id"]
    replacement = Declaration(**(doc | {"reference": "Revised agreement"}))
    with pytest.raises(Conflict):
        ops.attach(k, Ledger(**(ledger | {"source": batch["source"]})), "reviewer", declaration=replacement)
    assert ops.detail(k)["review_id"] == old
    assert len(ops.detail(k)["sources"]) == 2
    ops.attach(
        k, Ledger(**(ledger | {"source": "Processor final report"})), "reviewer", declaration=replacement
    )
    drain(ops)
    with pytest.raises(Conflict):
        ops.action(k, "approve", "reviewer", "Stale screen", old)
    assert len(ops.detail(k)["sources"]) == 4
    assert approve(ops, k)["status"] == "published"


def test_local_model_excludes_every_refuted_mapping(ops, monkeypatch):
    monkeypatch.setenv("DRIFTGUARD_LLAMA_URL", "http://localhost:8096")
    menus = []

    def mock(url, **kwargs):
        body = kwargs["json"]
        options = body["response_format"]["json_schema"]["schema"]["properties"]["choice"]["enum"]
        if "per_version" in options:
            menus.append(options)
            choice = options[-1]
        else:
            choice = options[0]
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "model": body["model"],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3},
                "choices": [{"message": {"content": json.dumps({"choice": choice})}}],
            },
        )

    monkeypatch.setattr(team.local_ai.httpx, "post", mock)
    data = inputs()
    data[0]["mode"] = "llama"
    result = approve(ops, submit(ops, data))
    assert result["status"] == "published"
    assert result["usage"]["calls"] == 8
    assert menus == [["per_version", "all_minor", "all_major"], ["per_version", "all_minor"], ["per_version"]]


def test_failed_inference_requires_explicit_fallback(ops, monkeypatch):
    monkeypatch.setenv("DRIFTGUARD_LLAMA_URL", "http://localhost:8096")

    def invalid(url, **kwargs):
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "model": kwargs["json"]["model"],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3},
                "choices": [{"message": {"content": json.dumps({"choice": "publish"})}}],
            },
        )

    monkeypatch.setattr(team.local_ai.httpx, "post", invalid)
    data = inputs()
    data[0]["mode"] = "llama"
    k = submit(ops, data)
    assert ops.detail(k)["status"] == "failed"
    ops.action(k, "retry-local", "operator")
    drain(ops)
    assert ops.detail(k)["status"] == "review"
    result = approve(ops, k)
    assert result["status"] == "published" and result["usage"]["calls"] == 1
    assert result["trace"][0]["failure"] and result["trace"][1]["mode"] == "local"


def test_process_exit_after_lease_recovers_without_duplicate_publication(ops):
    batch, ledger, doc = inputs()
    k = ops.submit(Batch(**batch), "operator")
    ops.attach(k, Ledger(**ledger), "reviewer", declaration=Declaration(**doc))
    assert ops.tick() and ops.detail(k)["stage"] == "investigate"
    child = """
import sys,os
import backend.operations as operations
from backend.store import Store
def interrupt_after_claim(*args):
    os._exit(33)
operations.agent_step=interrupt_after_claim
operations.Operations(Store(sys.argv[1])).tick()
"""
    result = subprocess.run([sys.executable, "-c", child, ops.store.path], timeout=20, check=False)
    assert result.returncode == 33
    restarted = Operations(Store(ops.store.path))
    assert restarted.detail(k)["status"] == "running" and not restarted.tick()
    with restarted.store.connection(True) as db:
        due = db.execute("SELECT due FROM jobs WHERE id=?", (k,)).fetchone()[0]
        assert 0 < due - time.time() <= 60
        db.execute("UPDATE jobs SET due=0 WHERE id=?", (k,))
    drain(restarted)
    assert approve(restarted, k)["postcheck"]["transactions"] == 4
    assert not restarted.tick()
    assert len(restarted.detail(k, True)["published"]) == 4


def test_timeout_retries_and_hard_model_call_limit(ops, monkeypatch):
    monkeypatch.setenv("DRIFTGUARD_LLAMA_URL", "http://localhost:8096")
    attempts = []

    def unavailable(*args, **kwargs):
        attempts.append("timeout")
        raise httpx.ReadTimeout("injected timeout")

    monkeypatch.setattr(team.local_ai.httpx, "post", unavailable)
    data = inputs()
    data[0]["mode"] = "llama"
    k = submit(ops, data)
    for round in range(3):
        if round:
            ops.action(k, "resume", "operator")
            drain(ops)
        while ops.detail(k)["status"] == "queued":
            with ops.store.connection(True) as db:
                db.execute("UPDATE jobs SET due=0 WHERE id=?", (k,))
            drain(ops)
        assert ops.detail(k)["status"] == "failed"
        assert len(attempts) == min((round + 1) * 4, 10)
    assert "budget exhausted" in ops.detail(k)["error"]
    assert not ops.detail(k, True)["published"]
