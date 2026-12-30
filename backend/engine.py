import json
import logging
import threading
import time
import uuid

import httpx

from backend.agents import challenge, investigate, model_proposal, propose, recovery_plan
from backend.domain import Patch, SCENARIOS, evaluate, execute_patch, fixture, summarize, validate_rows
from backend.store import Store, dumps, now

log = logging.getLogger("driftguard.worker")
TERMINAL = {"recovered", "escalated", "failed", "paused", "rolled_back"}
STAGES = ["investigating", "proposing", "validating", "staging", "publishing"]


class Conflict(Exception):
    pass


class Engine:
    def __init__(self, store: Store, interval: float = 0.65):
        self.store, self.interval = store, interval
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="driftguard-worker")
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=20)

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("Worker tick failed; durable lease allows retry")
            self.stop_event.wait(self.interval)

    def create(self, scenario: str, key: str, mode="deterministic", fault="none"):
        if scenario not in SCENARIOS:
            raise ValueError("Unknown scenario")
        incident_id = "INC-" + uuid.uuid4().hex[:8].upper()
        sample = fixture(scenario, incident_id)
        baseline = evaluate(sample["raw"], sample["ledger"], Patch(field="amount", unit="major"), scenario != "ambiguous")
        payload = {
            "title": SCENARIOS[scenario]["name"], "severity": SCENARIOS[scenario]["severity"], "mode": mode,
            "fault": fault, "fault_injected": False, "synthetic": True,
            "raw": sample["raw"], "ledger": sample["ledger"], "evidence": sample["evidence"],
            "baseline": baseline, "expected_summary": summarize(sample["ledger"]),
            "before_summary": summarize(baseline["rows"]), "candidates": [], "attempts": 0,
            "replays": 0, "retry_count": 0, "decision": None, "started_epoch": time.time(),
            "usage": {"provider": "deterministic", "model": None, "input_tokens": 0, "output_tokens": 0, "estimated_cost_usd": 0},
        }
        with self.store.connection(write=True) as db:
            existing = db.execute("SELECT id,scenario,payload FROM incidents WHERE idempotency_key=?", (key,)).fetchone()
            if existing:
                old = json.loads(existing["payload"])
                if existing["scenario"] != scenario or old["mode"] != mode or old["fault"] != fault:
                    raise Conflict("Idempotency key already belongs to a different request")
                return self.store.incident(existing["id"])
            payload["base_version"] = self.store.active(db)
            stamp = now()
            db.execute("INSERT INTO incidents(id,idempotency_key,scenario,status,stage,created_at,updated_at,payload) VALUES (?,?,?,?,?,?,?,?)",
                       (incident_id, key, scenario, "queued", "investigating", stamp, stamp, dumps(payload)))
            self.store.insert_sources(db, incident_id, sample)
            self.store.event(db, incident_id, "Monitor", "Data contract violation detected. Batch quarantined; the last verified version remains active.", "warning",
                             {"failed_checks": [c["id"] for c in baseline["checks"] if not c["passed"]]})
        return self.store.incident(incident_id)

    def claim(self):
        token = uuid.uuid4().hex
        with self.store.connection(write=True) as db:
            row = db.execute("SELECT * FROM incidents WHERE status IN ('queued','running') AND lease_until < ? ORDER BY updated_at LIMIT 1", (time.time(),)).fetchone()
            if row is None:
                return None
            db.execute("UPDATE incidents SET status='running', lease_token=?, lease_until=? WHERE id=?", (token, time.time() + 60, row["id"]))
            return dict(row), token

    def tick(self):
        claim = self.claim()
        if claim is None:
            return False
        row, token = claim
        incident_id, scenario, stage = row["id"], row["scenario"], row["stage"]
        payload = json.loads(row["payload"])
        # Never trust mutable checkpoint state as the acceptance oracle.
        source = self.store.sources(incident_id)
        payload["raw"], payload["ledger"] = source["raw"], source["ledger"]
        payload["evidence"] = source["evidence"] + [e for e in payload["evidence"] if e["kind"] == "human_attestation"]
        status, next_stage, messages, stage_rows = "running", stage, [], None
        try:
            # Simulated worker death is a checkpoint pause, explicitly labelled in UI.
            # Real abrupt process death is separately covered by subprocess tests.
            if payload["fault"] == "worker_crash" and not payload["fault_injected"] and stage == "staging":
                payload["fault_injected"] = True
                status = "paused"
                messages.append(("Executor", "Injected worker interruption at the staging checkpoint. Resume continues from this durable checkpoint.", "warning"))
            elif payload["fault"] == "tool_timeout" and not payload["fault_injected"] and stage == "proposing":
                payload["fault_injected"] = True
                payload["retry_count"] += 1
                messages.append(("Repair Engineer", "Injected tool timeout. No candidate committed; retry scheduled from the same checkpoint.", "warning"))
            elif stage == "investigating":
                payload["investigation"] = investigate(scenario, payload["evidence"])
                payload["challenges"] = challenge(payload["raw"])
                payload["plan"] = recovery_plan()
                next_stage = "proposing"
                messages.append(("Investigator", payload["investigation"]["summary"], "info"))
                messages.append(("Challenger", f"Selected {len(payload['challenges'])} edge cases: legacy units, refunds, zero values, and rounding boundaries.", "info"))
            elif stage == "proposing":
                proposals = propose(scenario, payload["decision"])
                if payload["mode"] == "openai":
                    # Errors are explicit; never silently present scripted output as model output.
                    result, usage = model_proposal(scenario, payload["evidence"], payload["raw"][:12])
                    payload["usage"] = usage
                    proposals.append(result)
                payload["candidates"] = [dict(c, id=f"PATCH-{i + 1:02d}", status="pending") for i, c in enumerate(proposals)]
                next_stage = "validating"
                messages.append(("Repair Engineer", f"Prepared {len(proposals)} restricted mapping candidates. Business contract and settlement ledger remain read-only.", "info"))
            elif stage == "validating":
                pending = next((c for c in payload["candidates"] if c["status"] == "pending"), None)
                if pending:
                    result = evaluate(payload["raw"], payload["ledger"], Patch(**pending["patch"]), payload["investigation"]["evidence_sufficient"])
                    pending["validation"] = {k: v for k, v in result.items() if k != "rows"}
                    pending["summary"] = summarize(result["rows"])
                    pending["status"] = "accepted" if result["passed"] else "rejected"
                    payload["attempts"] += 1
                    reason = f"{result['mismatch_count']} transaction mismatches" if result["execution_succeeded"] else result["execution_error"]
                    if not payload["investigation"]["evidence_sufficient"]:
                        reason = "insufficient evidence for the unit mapping"
                    messages.append(("Validator", f"{pending['id']} {'passed all checks' if result['passed'] else 'rejected: ' + str(reason)}.", "success" if result["passed"] else "warning"))
                if not any(c["status"] == "pending" for c in payload["candidates"]):
                    accepted = [c for c in payload["candidates"] if c["status"] == "accepted"]
                    if not accepted:
                        status = "escalated"
                        payload["escalation_reason"] = "No candidate satisfies the evidence and independent business checks. A human must supply documented mapping evidence." if scenario == "ambiguous" else "All candidates failed independent validation. Review the evidence before retrying."
                        messages.append(("Recovery Planner", payload["escalation_reason"], "warning"))
                    else:
                        payload["selected_candidate"] = accepted[-1]["id"] if payload["mode"] == "openai" else accepted[0]["id"]
                        next_stage = "staging"
            elif stage == "staging":
                selected = next(c for c in payload["candidates"] if c["id"] == payload["selected_candidate"])
                result = evaluate(payload["raw"], payload["ledger"], Patch(**selected["patch"]), payload["investigation"]["evidence_sufficient"])
                if not result["passed"]:
                    raise ValueError("Selected candidate failed staging revalidation")
                stage_rows = result["rows"]
                payload["after_summary"] = summarize(stage_rows)
                next_stage = "publishing"
                messages.append(("Recovery Planner", "Rebuilt the affected batch in isolated staging, following the lineage order. All business checks passed.", "success"))
            elif stage == "publishing":
                pass  # Publication is performed below, inside the fenced transaction.
            else:
                raise ValueError("Unknown persisted stage")
        except httpx.TimeoutException:
            payload["retry_count"] += 1
            if payload["retry_count"] <= 3:
                status = "queued"
                messages.append(("Executor", f"Model tool timed out. Bounded retry {payload['retry_count']}/3 scheduled; checkpoint preserved.", "warning"))
            else:
                status = "failed"
                payload["error"] = "Model tool timed out after three automatic retries. Resume after checking the provider."
                messages.append(("Executor", payload["error"], "error"))
        except Exception as exc:
            # No HTTP request headers, API key or raw provider body in client-visible messages.
            status = "failed"
            payload["error"] = f"{type(exc).__name__}: {str(exc)[:180]}" if payload["mode"] != "openai" else f"Model/worker step failed ({type(exc).__name__}). Check server configuration and retry."
            messages.append(("Executor", payload["error"], "error"))
        with self.store.connection(write=True) as db:
            current = db.execute("SELECT lease_token,lease_until FROM incidents WHERE id=?", (incident_id,)).fetchone()
            if current["lease_token"] != token or current["lease_until"] < time.time():
                # Fencing prevents an old worker from committing after another worker resumes.
                return True
            if stage_rows is not None:
                db.execute("DELETE FROM staging_rows WHERE incident_id=?", (incident_id,))
                db.executemany("INSERT INTO staging_rows VALUES (?,?,?,?,?,?)", [
                    (incident_id, r["transaction_id"], r["amount_cents"], r["commission_cents"], r["currency"], r["merchant"]) for r in stage_rows])
            if stage == "publishing" and status == "running":
                staged = [dict(r) for r in db.execute("SELECT transaction_id,amount_cents,commission_cents,currency,merchant FROM staging_rows WHERE incident_id=? ORDER BY transaction_id", (incident_id,))]
                verified = validate_rows(staged, payload["ledger"], payload["investigation"]["evidence_sufficient"])
                active = self.store.active(db)
                if not verified["passed"]:
                    status = "failed"
                    payload["error"] = "Staging integrity check failed; publication blocked."
                    messages.append(("Executor", payload["error"], "error"))
                elif active != payload["base_version"]:
                    # Rebase on a concurrently published verified version, then revalidate.
                    payload["base_version"] = active
                    next_stage = "staging"
                    messages.append(("Executor", "Active version changed concurrently. Rebase and revalidate before publication.", "warning"))
                else:
                    version = "v-" + incident_id[4:].lower()
                    other_rows = [dict(r) for r in db.execute("SELECT transaction_id,amount_cents,commission_cents,currency,merchant FROM version_rows WHERE version_id=? AND batch_id<>?", (active, incident_id))]
                    db.execute("INSERT INTO versions VALUES (?,?,?,?,?)", (version, active, incident_id, now(), dumps(summarize(other_rows + staged))))
                    db.execute("INSERT INTO version_rows SELECT ?,batch_id,transaction_id,amount_cents,commission_cents,currency,merchant FROM version_rows WHERE version_id=? AND batch_id<>?", (version, active, incident_id))
                    self.store.insert_rows(db, version, incident_id, staged)
                    db.execute("UPDATE settings SET value=? WHERE key='active_version' AND value=?", (version, active))
                    payload["published_version"] = version
                    payload["previous_version"] = active
                    payload["publication_validation"] = verified
                    status, next_stage = "recovered", "complete"
                    messages.append(("Executor", f"Published {version} through an atomic version switch. {len(staged)} unique transactions recovered; prior version retained.", "success"))
            if status in TERMINAL:
                payload["duration_ms"] = round((time.time() - payload["started_epoch"]) * 1000)
            for role, message, level in messages:
                self.store.event(db, incident_id, role, message, level)
            self.store.save(db, incident_id, status, next_stage, payload)
        return True

    def drain(self, max_ticks=100):
        for _ in range(max_ticks):
            if not self.tick():
                return
        raise RuntimeError("Worker did not converge")

    def resume(self, incident_id):
        with self.store.connection(write=True) as db:
            row = db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
            if not row:
                raise KeyError(incident_id)
            if row["status"] not in ("paused", "failed"):
                raise Conflict("Only a paused or failed run can be resumed")
            payload = json.loads(row["payload"])
            payload.pop("error", None)
            payload["retry_count"] += 1
            self.store.save(db, incident_id, "queued", "staging" if row["stage"] == "publishing" else row["stage"], payload)
            self.store.event(db, incident_id, "Operator", "Resume requested from the last committed checkpoint.")
        return self.store.incident(incident_id)

    def attest(self, incident_id, unit, note):
        with self.store.connection(write=True) as db:
            row = db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
            if not row:
                raise KeyError(incident_id)
            if row["scenario"] != "ambiguous" or row["status"] != "escalated":
                raise Conflict("Attestation is available only for an escalated ambiguous incident")
            payload = json.loads(row["payload"])
            payload.setdefault("prior_attempts", []).append({"candidates": payload["candidates"], "decision": payload["decision"]})
            payload["decision"] = {"unit": unit, "note": note, "at": now()}
            payload["evidence"].append({"id": f"EV-H{len(payload['prior_attempts']):02d}", "kind": "human_attestation", "source": "operator decision", "trusted": True, "content": f"Operator attests {unit} units. {note}"})
            payload["candidates"] = []
            payload.pop("escalation_reason", None)
            self.store.save(db, incident_id, "queued", "investigating", payload)
            self.store.event(db, incident_id, "Operator", "Mapping evidence recorded. Candidates will be re-evaluated; this does not bypass validation.", data=payload["decision"])
        return self.store.incident(incident_id)

    def replay(self, incident_id):
        with self.store.connection(write=True) as db:
            row = db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
            if not row:
                raise KeyError(incident_id)
            if row["status"] != "recovered":
                raise Conflict("Replay verification requires a recovered incident")
            payload = json.loads(row["payload"])
            version = payload["published_version"]
            rows = [dict(r) for r in db.execute("SELECT transaction_id,amount_cents,commission_cents,currency,merchant FROM version_rows WHERE version_id=? AND batch_id=?", (version, incident_id))]
            selected = next(c for c in payload["candidates"] if c["id"] == payload["selected_candidate"])
            replayed = execute_patch(payload["raw"] * 2, Patch(**selected["patch"]))
            check = validate_rows(replayed, rows, True)
            if not check["passed"]:
                raise Conflict("Replay did not reproduce the committed batch")
            payload["replays"] += 1
            payload["replay_proof"] = {"input_deliveries": len(payload["raw"]) * 2, "output_transactions": len(replayed), "additional_published_rows": 0, "passed": True, "at": now()}
            self.store.save(db, incident_id, row["status"], row["stage"], payload)
            self.store.event(db, incident_id, "Executor", "Reprocessed two copies of the batch. Output matches the committed version; idempotency prevented additional publication.", "success", payload["replay_proof"])
        return self.store.incident(incident_id)

    def rollback(self, incident_id):
        with self.store.connection(write=True) as db:
            row = db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
            if not row:
                raise KeyError(incident_id)
            payload = json.loads(row["payload"])
            if row["status"] != "recovered" or self.store.active(db) != payload.get("published_version"):
                raise Conflict("Only the active incident version can be rolled back; newer changes must be rolled back first")
            db.execute("UPDATE settings SET value=? WHERE key='active_version'", (payload["previous_version"],))
            self.store.save(db, incident_id, "rolled_back", "complete", payload)
            self.store.event(db, incident_id, "Operator", f"Restored {payload['previous_version']} atomically. Both versions and all evidence are retained.", "warning")
        return self.store.incident(incident_id)
