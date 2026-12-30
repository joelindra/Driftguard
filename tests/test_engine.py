import json
import os
import subprocess
import sys
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest

from backend.domain import summarize
from backend.engine import Conflict, Engine
from backend.store import Store


@pytest.fixture
def engine(tmp_path):
    return Engine(Store(str(tmp_path / "test.sqlite3")))


def completed(engine, scenario="unit_drift", key="test-run-01", fault="none"):
    run = engine.create(scenario, key, fault=fault)
    engine.drain()
    return engine.store.incident(run["id"])


def test_full_recovery_staging_real_views_and_idempotency(engine):
    before = engine.store.overview()
    run = completed(engine)
    assert run["status"] == "recovered"
    assert [c["status"] for c in run["candidates"]] == ["rejected", "accepted"]
    after = engine.store.overview()
    assert after["business"]["transactions"] == before["business"]["transactions"] + 36
    assert after["business"]["revenue_cents"] == before["business"]["revenue_cents"] + run["expected_summary"]["revenue_cents"]
    assert after["active_version"] == run["published_version"]
    with engine.store.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM staging_rows").fetchone()[0] == 36
        assert db.execute("SELECT SUM(revenue_cents) FROM dashboard").fetchone()[0] == after["business"]["revenue_cents"]
        assert db.execute("SELECT SUM(commission_cents) FROM commissions").fetchone()[0] == after["business"]["commission_cents"]
    duplicate = engine.create("unit_drift", "test-run-01")
    assert duplicate["id"] == run["id"]
    assert len(engine.store.overview()["incidents"]) == 1
    for _ in range(3):
        replay = engine.replay(run["id"])
    assert replay["replays"] == 3
    assert replay["replay_proof"]["additional_published_rows"] == 0
    assert engine.store.overview()["business"] == after["business"]


def test_idempotency_key_conflict(engine):
    engine.create("unit_drift", "same-key")
    with pytest.raises(Conflict):
        engine.create("schema_drift", "same-key")


def test_escalation_then_wrong_attestation_then_correct_repair(engine):
    original = engine.store.overview()["active_version"]
    run = completed(engine, "ambiguous")
    assert run["status"] == "escalated"
    assert engine.store.overview()["active_version"] == original
    engine.attest(run["id"], "major", "Vendor says dollars, but this deliberately incorrect claim must be rejected.")
    engine.drain()
    assert engine.store.incident(run["id"])["status"] == "escalated"
    assert engine.store.overview()["active_version"] == original
    engine.attest(run["id"], "minor", "Synthetic vendor confirmation V2: amount values are USD cents for this batch.")
    engine.drain()
    final = engine.store.incident(run["id"])
    assert final["status"] == "recovered"
    assert len(final["prior_attempts"]) == 2
    assert len([e for e in final["evidence"] if e["kind"] == "human_attestation"]) == 2


def test_restart_after_injected_checkpoint_pause(engine):
    run = completed(engine, fault="worker_crash")
    assert run["status"] == "paused"
    assert run["stage"] == "staging"
    new_engine = Engine(Store(engine.store.path))
    new_engine.resume(run["id"])
    new_engine.drain()
    final = new_engine.store.incident(run["id"])
    assert final["status"] == "recovered"
    assert final["attempts"] == 2


def test_injected_timeout_retries(engine):
    run = completed(engine, fault="tool_timeout")
    assert run["status"] == "recovered"
    assert run["retry_count"] == 1


def test_real_provider_timeout_is_bounded(engine, monkeypatch):
    def timeout(*args):
        raise httpx.ReadTimeout("synthetic network deadline")
    monkeypatch.setattr("backend.engine.model_proposal", timeout)
    run = engine.create("unit_drift", "model-timeout", mode="openai")
    engine.drain()
    final = engine.store.incident(run["id"])
    assert final["status"] == "failed"
    assert final["retry_count"] == 4
    assert len(final["candidates"]) == 0
    assert engine.store.overview()["active_version"] == "v000-baseline"


def test_rollback_restores_totals_and_retains_versions(engine):
    before = engine.store.overview()
    first = completed(engine)
    second = completed(engine, "schema_drift", "second-run")
    with pytest.raises(Conflict):
        engine.rollback(first["id"])
    engine.rollback(second["id"])
    engine.rollback(first["id"])
    after = engine.store.overview()
    assert after["active_version"] == before["active_version"]
    assert after["business"] == before["business"]
    assert len(after["versions"]) == 3


def test_parallel_workers_do_not_duplicate_publish_or_lose_batches(engine):
    runs = [engine.create(s, f"parallel-{i}") for i, s in enumerate(["unit_drift", "schema_drift", "unit_drift", "schema_drift"])]
    engines = [Engine(Store(engine.store.path)) for _ in range(4)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda worker: worker.drain(), engines))
    engine.drain()
    overview = engine.store.overview()
    assert all(engine.store.incident(r["id"])["status"] == "recovered" for r in runs)
    assert overview["business"]["transactions"] == 36 * 5
    assert len(overview["versions"]) == 5
    assert len({r["transaction_id"] for r in overview["active_rows"]}) == 36 * 5


def test_staging_tamper_is_caught_at_publication(engine):
    run = engine.create("unit_drift", "tamper-staging")
    while engine.store.incident(run["id"])["stage"] != "publishing":
        engine.tick()
    with engine.store.connection(write=True) as db:
        db.execute("UPDATE staging_rows SET amount_cents=0 WHERE incident_id=?", (run["id"],))
    engine.tick()
    assert engine.store.incident(run["id"])["status"] == "failed"
    assert engine.store.overview()["active_version"] == "v000-baseline"
    engine.resume(run["id"])
    engine.drain()
    assert engine.store.incident(run["id"])["status"] == "recovered"


def test_independent_source_tables_cannot_be_rewritten(engine):
    run = engine.create("unit_drift", "immutable-source")
    for table in ("raw_events", "settlement_ledger", "source_documents"):
        with pytest.raises(sqlite3.IntegrityError, match="Immutable"):
            with engine.store.connection(write=True) as db:
                db.execute(f"UPDATE {table} SET payload='{{}}' WHERE incident_id=?", (run["id"],))
        with pytest.raises(sqlite3.IntegrityError, match="Immutable"):
            with engine.store.connection(write=True) as db:
                db.execute(f"DELETE FROM {table} WHERE incident_id=?", (run["id"],))
    engine.drain()
    assert engine.store.incident(run["id"])["status"] == "recovered"


def test_checkpoint_tamper_cannot_replace_acceptance_oracle(engine):
    run = engine.create("schema_drift", "oracle-separation")
    with engine.store.connection(write=True) as db:
        row = db.execute("SELECT payload FROM incidents WHERE id=?", (run["id"],)).fetchone()
        payload = json.loads(row["payload"])
        payload["ledger"] = []
        payload["raw"] = []
        db.execute("UPDATE incidents SET payload=? WHERE id=?", (json.dumps(payload), run["id"]))
    engine.drain()
    final = engine.store.incident(run["id"])
    assert final["status"] == "recovered"
    assert final["after_summary"]["transactions"] == 36


def test_stale_worker_cannot_commit(engine, monkeypatch):
    run = engine.create("unit_drift", "lease-fencing")
    original = engine.claim
    def supersede():
        claim = original()
        with engine.store.connection(write=True) as db:
            db.execute("UPDATE incidents SET lease_token='replacement',lease_until=? WHERE id=?", (time.time() + 60, run["id"]))
        return claim
    monkeypatch.setattr(engine, "claim", supersede)
    engine.tick()
    assert engine.store.incident(run["id"])["stage"] == "investigating"
    assert len(engine.store.incident(run["id"])["events"]) == 1


def test_os_process_death_recovers_expired_lease(tmp_path):
    path = str(tmp_path / "kill-test.sqlite3")
    ready = tmp_path / "worker-ready"
    store = Store(path)
    engine = Engine(store)
    run = engine.create("schema_drift", "process-kill")
    code = """
import sys, time
from pathlib import Path
from backend.engine import Engine
from backend.store import Store
engine = Engine(Store(sys.argv[1]))
engine.tick()
engine.claim()
Path(sys.argv[2]).write_text('claimed')
time.sleep(60)
"""
    process = subprocess.Popen([sys.executable, "-c", code, path, str(ready)], cwd=Path(__file__).resolve().parents[1],
                               creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    try:
        deadline = time.time() + 10
        while not ready.exists() and time.time() < deadline:
            time.sleep(0.05)
        assert ready.exists(), "Child worker never claimed the run"
        process.kill()
        process.wait(timeout=5)
        restarted = Engine(Store(path))
        assert restarted.tick() is False  # Active lease has not expired yet.
        # Fast-forward the lease clock instead of sleeping 60 seconds in the test.
        with store.connection(write=True) as db:
            db.execute("UPDATE incidents SET lease_until=? WHERE id=?", (time.time() - 1, run["id"]))
        restarted.drain()
        final = store.incident(run["id"])
        assert final["status"] == "recovered"
        assert final["attempts"] == 2
        assert store.overview()["business"]["transactions"] == 72
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
