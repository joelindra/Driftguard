"""Durable feed ingestion, versioned mappings and auditable publication."""

import json
import logging
import os
import re
import sqlite3
import time
import uuid
from datetime import datetime
from pathlib import Path

import httpx

from backend import local_ai, team
from backend.contracts import (
    Batch,
    Declaration,
    Ledger,
    applicable,
    assess,
    digest,
    edge_probes,
    execute,
    profile,
)
from backend.domain import summarize, validate_rows
from backend.engine import Conflict
from backend.store import dumps, now

LOG = logging.getLogger(__name__)
COLS = "transaction_id, merchant, currency, amount_cents, commission_cents"


def lineage(db):
    """Read graph edges from the deployed SQLite view definitions."""
    views = dict(db.execute("SELECT name,sql FROM sqlite_master WHERE type='view' AND name LIKE 'feed_%'"))
    relevant = {"feed_transactions", "feed_commissions", "feed_revenue", "feed_dashboard"}
    if not relevant <= set(views):
        raise Conflict("Required pipeline views are missing")
    edges = [["vendor", "feed_transactions"]]
    for name in sorted(relevant):
        for dep in re.findall(r"\b(?:FROM|JOIN)\s+([a-zA-Z_0-9]+)", views[name], re.IGNORECASE):
            if dep in relevant:
                edges.append([dep, name])
    todo = relevant | {"vendor"}
    order = []
    while todo:
        nodes = sorted(n for n in todo if not any(b == n and a in todo for a, b in edges))
        if not nodes:
            raise Conflict("Dependency cycle")
        order.extend(nodes)
        todo.difference_update(nodes)
    return {"edges": edges, "order": order, "revision": digest({key: views[key] for key in sorted(views)})}


def audit(db, key, actor, action, detail=""):
    db.execute(
        "INSERT INTO journal(run,at,actor,action,detail) VALUES (?,?,?,?,?)",
        (key, now(), actor, action, detail),
    )


def save(db, key, state, status, stage, delay=0):
    state["duration_ms"] = round(1000 * (time.time() - state["start"]))
    db.execute(
        "UPDATE jobs SET state=?,status=?,stage=?,updated=?,lease=NULL,due=? WHERE id=?",
        (dumps(state), status, stage, now(), time.time() + delay, key),
    )


def head(db, feed):
    row = db.execute(
        "SELECT r.* FROM feed_heads f JOIN releases r ON r.id=f.release WHERE f.feed=?", (feed,)
    ).fetchone()
    return dict(row) if row else {}


def read(db, key):
    job = db.execute("SELECT * FROM jobs WHERE id=?", (key,)).fetchone()
    if not job:
        raise KeyError(key)
    batch = json.loads(db.execute("SELECT payload FROM imports WHERE id=?", (key,)).fetchone()[0])
    refs = {}
    for r in db.execute("SELECT * FROM references_in WHERE run=? ORDER BY revision", (key,)):
        refs[r["kind"]] = json.loads(r["payload"])
    return dict(job), json.loads(job["state"]), batch, refs


def head_inputs(db, batch, refs):
    active = head(db, batch["feed"])
    doc = refs.get("declaration") or (json.loads(active["declaration"]) if active else None)
    mapping = (
        json.loads(active["mapping"])
        if active
        else {
            "rules": [
                {"version": v, "field": "amount", "unit": "major"} for v in sorted(profile(batch["rows"]))
            ]
        }
    )
    return active, doc if applicable(batch, doc) else None, mapping


def context(db, batch, refs):
    active, doc, previous = head_inputs(db, batch, refs)
    target = {"rules": doc["rules"]} if doc else None
    raw = batch["rows"]
    _rows, baseline = assess(raw, refs["ledger"]["rows"], previous, bool(doc and target == previous))
    diff = [c["id"] for c in baseline["checks"] if not c["passed"]]
    profiles = profile(raw)
    alerts = []
    if active:
        prev = json.loads(db.execute("SELECT payload FROM imports WHERE id=?", (active["id"],)).fetchone()[0])
        if len(raw) > 3 * len(prev["rows"]) or 3 * len(raw) < len(prev["rows"]):
            alerts.append("Volume changed by more than 3×")
        if datetime.fromisoformat(batch["observed_at"]) < datetime.fromisoformat(prev["observed_at"]):
            alerts.append("Out-of-order delivery")
        before_profile = profile(prev["rows"])
        if any(
            v not in before_profile or set(g["fields"]) != set(before_profile[v]["fields"])
            for v, g in profiles.items()
        ):
            alerts.append("New version or changed fields")
    if time.time() - datetime.fromisoformat(batch["observed_at"]).timestamp() > 3600 * float(
        os.getenv("DRIFTGUARD_FRESH_HOURS", "24")
    ):
        alerts.append("Stale delivery")
    if not doc:
        alerts.append("Missing, expired or incomplete declaration")
    graph = lineage(db)
    if active and active["lineage"] != graph["revision"]:
        alerts.append("Pipeline view definitions changed")
    state = {
        "base": active.get("id"),
        "profile": profiles,
        "lineage": graph,
        "evidence_hash": digest([batch, refs]),
        "previous_mapping": previous,
        "baseline": baseline,
        "failures": diff,
        "alerts": alerts,
        "reused": bool(
            active
            and doc
            and target == previous
            and baseline["passed"]
            and active["declaration"] == dumps(doc)
        ),
        "declaration": doc,
        "attempts": [],
        "retries": 0,
    }
    return state


def check_candidate(batch, refs, state, mapping, extra):
    doc = state["declaration"]
    target = {"rules": doc["rules"]}
    equal = digest(mapping) == digest(target)
    rows, report = assess(batch["rows"], refs["ledger"]["rows"], mapping, equal)
    probes = edge_probes(target, mapping, extra)
    report["probes"] = probes
    report["passed"] = report["passed"] and all(p["passed"] for p in probes)
    return rows, report


def agent_step(stage, state, batch, refs):
    """Each checkpoint invokes at most one model. The caller fences writes."""
    doc = state["declaration"]
    public_doc = (
        {k: doc[k] for k in ("rules", "statement", "effective_from", "effective_until")} if doc else None
    )
    if stage == "investigate":
        ctx = {
            "schema": state["profile"],
            "declaration": public_doc,
            "transform": state["previous_mapping"],
            "monitor": {"failures": state["failures"], "alerts": state["alerts"]},
            "lineage": state["lineage"],
        }
        diagnosis = team.run(state, "investigator", ctx)
        state["diagnosis"] = diagnosis
        if not doc or not diagnosis["sufficient"]:
            return (
                "held",
                "evidence",
                "Provide a valid declaration covering every version and the observation date.",
                None,
            )
        if "declaration" not in diagnosis["citations"]:
            return "held", "evidence", "Diagnosis did not cite the declaration.", None
        return "queued", "propose", diagnosis["reason"], None
    if stage == "propose":
        prior = state["attempts"]
        feedback = None
        if prior:
            report = prior[-1]["result"]
            feedback = {
                "previous": prior[-1]["mapping"],
                "rejected": [p["mapping"] for p in prior],
                "failed": [c["id"] for c in report["checks"] if not c["passed"]],
                "probe_counterexamples": [p for p in report["probes"] if not p["passed"]][:5],
            }
        repair = team.run(
            state,
            "repair",
            {
                "schema": state["profile"],
                "diagnosis": state["diagnosis"],
                "declaration": public_doc,
                "feedback": feedback,
            },
        )
        prior.append({**repair, "feedback": feedback})
        return "queued", "challenge", repair["reason"], None
    if stage == "challenge":
        attempt = state["attempts"][-1]
        extra = team.run(state, "challenger", {"mapping": attempt["mapping"], "declaration": public_doc})
        attempt["extra"] = extra["amounts_cents"]
        return "queued", "validate", extra["reason"], None
    if stage == "validate":
        attempt = state["attempts"][-1]
        rows, report = check_candidate(batch, refs, state, attempt["mapping"], attempt["extra"])
        attempt["result"] = report
        if not report["passed"]:
            # Repeating a mapping already identical to the contract cannot fix a bad ledger or corrupted delivery.
            if len(state["attempts"]) >= 3 or attempt["mapping"] == {"rules": doc["rules"]}:
                return (
                    "held",
                    "evidence",
                    "Reconciliation failed. Check settlement, vendor input and the declaration.",
                    None,
                )
            return (
                "queued",
                "propose",
                "Rejected. Send only failed check names and synthetic counterexamples for revision.",
                None,
            )
        state["mapping"] = attempt["mapping"]
        state["summary"] = summarize(rows)
        return "queued", "plan", "The mapping passed the contract, settlement and generated probes.", None
    if stage == "plan":
        state["plan"] = team.run(
            state,
            "planner",
            {
                "lineage": state["lineage"],
                "alerts": state["alerts"],
                "changed": not state["reused"],
                "probe_count": len(state["attempts"][-1]["result"]["probes"]),
            },
        )
        return "queued", "stage", state["plan"]["reason"], None
    if stage == "stage":
        rows, report = check_candidate(batch, refs, state, state["mapping"], state["attempts"][-1]["extra"])
        if not report["passed"]:
            return "held", "evidence", "Staging validation failed.", None
        state["stage_hash"] = digest(sorted(rows, key=lambda x: x["transaction_id"]))
        required = not state["reused"] or state["alerts"] or state["plan"]["review"]
        return (
            ("review" if required else "queued"),
            "publish",
            (
                "Verified staging awaits approval."
                if required
                else "Reused approved mapping. Staging verified."
            ),
            rows,
        )
    raise ValueError("Invalid checkpoint")


class Operations:
    def __init__(self, store):
        self.store = store
        with store.connection() as db:
            db.executescript(Path(__file__).with_name("operations.sql").read_text(encoding="utf-8"))
            for table in ("imports", "references_in", "journal", "releases", "settled_import"):
                for op in ("UPDATE", "DELETE"):
                    db.execute(
                        f"CREATE TRIGGER IF NOT EXISTS lock_{table}_{op} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'Append only'); END"
                    )

    def submit(self, message: Batch, actor):
        batch = message.model_dump(mode="json")
        if len(profile(batch["rows"])) > 24 or len(dumps(batch).encode()) > 4_000_000:
            raise Conflict("At most 24 schema versions and 4 MB per batch")
        if batch["mode"] == "openai" and not (os.getenv("OPENAI_MODEL") and os.getenv("OPENAI_API_KEY")):
            raise Conflict("OpenAI is not configured on the server")
        if batch["mode"] == "llama" and not local_ai.available():
            raise Conflict("Local inference is not configured")
        key = "RUN-" + uuid.uuid4().hex[:16]
        with self.store.connection(True) as db:
            prior = db.execute(
                "SELECT id,fingerprint FROM imports WHERE feed=? AND batch=?",
                (batch["feed"], batch["batch_id"]),
            ).fetchone()
            if prior:
                if digest(batch) != prior["fingerprint"]:
                    raise Conflict("This feed and batch ID already identify a different delivery")
                return prior["id"]
            if db.execute(
                "SELECT 1 FROM imports WHERE feed=? AND synthetic<>?", (batch["feed"], batch["synthetic"])
            ).fetchone():
                raise Conflict("Use separate names for sample feeds and real feeds")
            db.execute(
                "INSERT INTO imports VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    key,
                    batch["feed"],
                    batch["batch_id"],
                    batch["synthetic"],
                    now(),
                    batch["observed_at"],
                    batch["source"],
                    dumps(batch),
                    digest(batch),
                    actor,
                ),
            )
            state = {
                "start": time.time(),
                "mode": batch["mode"],
                "trace": [],
                "history": [],
                "replays": 0,
                "usage": {
                    "calls": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "elapsed_ms": 0,
                    "estimated_cost_usd": None if batch["mode"] == "openai" else 0,
                    "model": {"openai": os.getenv("OPENAI_MODEL"), "llama": local_ai.NAME}.get(batch["mode"]),
                },
            }
            db.execute(
                "INSERT INTO jobs VALUES (?,?,?,?,NULL,0,?)",
                (key, "waiting", "settlement", now(), dumps(state)),
            )
            audit(db, key, actor, "Received batch", "Quarantined until an independent settlement arrives.")
        return key

    def attach(self, key, body: Ledger | Declaration, actor, *, declaration: Declaration | None = None):
        with self.store.connection(True) as db:
            if declaration is not None:
                self._record(db, key, declaration, actor)
            self._record(db, key, body, actor)

    def _record(self, db, key, body, actor):
        kind = "ledger" if isinstance(body, Ledger) else "declaration"
        value = body.model_dump(mode="json")
        job, state, batch, refs = read(db, key)
        if refs.get(kind) == value:
            return
        if job["status"] not in ("waiting", "held", "failed", "review") and not (
            job["stage"] == "monitor" and job["status"] == "queued"
        ):
            raise Conflict("Evidence is locked while processing and after publication")
        if kind == "ledger" and value["source"].casefold() == batch["source"].casefold():
            raise Conflict("Settlement needs a different source reference")
        if kind == "declaration" and not applicable(batch, value):
            raise Conflict("Check the feed, schema versions and effective dates")
        rev = (
            db.execute("SELECT COUNT(*) FROM references_in WHERE run=? AND kind=?", (key, kind)).fetchone()[0]
            + 1
        )
        db.execute(
            "INSERT INTO references_in VALUES (?,?,?,?,?,?,?)",
            (key, kind, rev, now(), actor, dumps(value), digest(value)),
        )
        audit(
            db,
            key,
            actor,
            "Recorded " + kind,
            f"Revision {rev} · {value.get('source') or value.get('reference')}",
        )
        if kind == "ledger" or "ledger" in refs:
            self.restart(db, key, state)

    @staticmethod
    def restart(db, key, state):
        if "baseline" in state:
            state["history"].append(
                {
                    k: state[k]
                    for k in (
                        "attempts",
                        "base",
                        "diagnosis",
                        "alerts",
                        "declaration",
                        "error",
                        "plan",
                        "approval",
                    )
                    if k in state
                }
            )
        clean = {k: state[k] for k in ("mode", "start", "trace", "usage", "history", "replays")}
        db.execute("DELETE FROM stage_import WHERE run=?", (key,))
        save(db, key, clean, "queued", "monitor")

    def tick(self):
        token = uuid.uuid4().hex
        with self.store.connection(True) as db:
            job = db.execute(
                "SELECT * FROM jobs WHERE status IN ('running','queued') AND due<=? ORDER BY updated LIMIT 1",
                (time.time(),),
            ).fetchone()
            if not job:
                return False
            key, stage = job["id"], job["stage"]
            job, state, batch, refs = read(db, key)
            if stage == "monitor":
                state.update(context(db, batch, refs))
                if state["reused"]:
                    state["attempts"] = [
                        {
                            "mapping": state["previous_mapping"],
                            "reason": "Apply the active release.",
                            "extra": [],
                        }
                    ]
                    state["diagnosis"] = {
                        "reason": "Active mapping reconciles against the new settlement.",
                        "citations": ["monitor", "transform", "declaration"],
                    }
                    state["plan"] = {
                        "order": state["lineage"]["order"],
                        "review": False,
                        "reason": "Reuse approved workflow",
                    }
                    state["mapping"] = state["previous_mapping"]
                    state["summary"] = state["baseline"]["summary"]
                    state["attempts"][0]["result"] = state["baseline"]
                save(db, key, state, "queued", "stage" if state["reused"] else "investigate")
                audit(
                    db,
                    key,
                    "Monitor",
                    "Verified active mapping" if state["reused"] else "Investigation opened",
                    ", ".join(state["alerts"] + state["failures"]),
                )
                return True
            if stage == "publish":
                self.publish(db, key, state, batch, refs)
                return True
            if stage in ("investigate", "propose", "challenge", "plan") and state["mode"] != "local":
                usage = state["usage"]
                if (
                    usage["calls"] >= 10
                    or usage["input_tokens"] + usage["output_tokens"] >= 48000
                    or usage["elapsed_ms"] >= 120000
                ):
                    state["error"] = "Model budget exhausted. Delivery held for manual investigation."
                    audit(db, key, "Controller", "Stopped", state["error"])
                    save(db, key, state, "failed", stage)
                    return True
                # Reserve the call in the same transaction as the lease, including across crashes.
                usage["calls"] += 1
                db.execute("UPDATE jobs SET state=? WHERE id=?", (dumps(state), key))
            db.execute(
                "UPDATE jobs SET lease=?,status='running',due=? WHERE id=?", (token, time.time() + 60, key)
            )
        delay = 0
        try:
            status, next_stage, message, rows = agent_step(stage, state, batch, refs)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            state["retries"] += 1
            delay = min(2 ** state["retries"], 16)
            status, next_stage, message, rows = (
                ("queued" if state["retries"] <= 3 else "failed"),
                stage,
                type(exc).__name__,
                None,
            )
        except Exception as exc:  # noqa: BLE001 - persist any failed stage before relinquishing the lease
            status, next_stage, message, rows = (
                "failed",
                stage,
                f"{type(exc).__name__} during {stage}. Check model configuration, budget and output format.",
                None,
            )
        with self.store.connection(True) as db:
            if not db.execute(
                "SELECT 1 FROM jobs WHERE id=? AND lease=? AND due>=?", (key, token, time.time())
            ).fetchone():
                return True
            if rows is not None:
                db.execute("DELETE FROM stage_import WHERE run=?", (key,))
                db.executemany(
                    "INSERT INTO stage_import VALUES (?,?,?,?,?,?)",
                    [
                        (
                            key,
                            r["transaction_id"],
                            r["merchant"],
                            r["currency"],
                            r["amount_cents"],
                            r["commission_cents"],
                        )
                        for r in rows
                    ],
                )
                if state["reused"]:
                    state["attempts"][0]["result"] = check_candidate(
                        batch, refs, state, state["mapping"], []
                    )[1]
            if status in ("failed", "held"):
                state["error"] = message
            audit(
                db,
                key,
                {
                    "investigate": "Investigator",
                    "propose": "Repair Engineer",
                    "challenge": "Challenger",
                    "plan": "Recovery Planner",
                }.get(stage, "Validator"),
                stage,
                message,
            )
            save(db, key, state, status, next_stage, delay)
        return True

    def publish(self, db, key, state, batch, refs):
        active, doc, _prior = head_inputs(db, batch, refs)
        if state["base"] != active.get("id") or state["lineage"] != lineage(db):
            audit(
                db,
                key,
                "Controller",
                "Rebase",
                "Feed version or dependencies changed. Review and checks reset.",
            )
            self.restart(db, key, state)
            return
        if not state.get("approval") and (not state["reused"] or state["alerts"] or state["plan"]["review"]):
            save(db, key, state, "review", "publish")
            return
        staged = [
            dict(r)
            for r in db.execute(
                f"SELECT {COLS} FROM stage_import WHERE run=? ORDER BY transaction_id", (key,)
            )
        ]

        def stop(message):
            state["error"] = message
            audit(db, key, "Controller", "Publication blocked", message)
            save(db, key, state, "held", "evidence")

        if (
            not doc
            or digest(doc) != digest(state["declaration"])
            or state["mapping"] != {"rules": doc["rules"]}
            or digest([batch, refs]) != state["evidence_hash"]
            or (state.get("approval") and state["approval"]["review_id"] != approval_id(state))
            or not staged
            or digest(staged) != state["stage_hash"]
            or not validate_rows(staged, refs["ledger"]["rows"], True)["passed"]
        ):
            stop("Staging or contract integrity failure. Reconcile the source and retry.")
            return
        if db.execute(
            """SELECT 1 FROM stage_import s JOIN feed_transactions t USING(transaction_id)
                         WHERE t.feed=? AND s.run=? LIMIT 1""",
            (batch["feed"], key),
        ).fetchone():
            stop("Transaction ID already published for this feed. Reconcile the duplicate delivery.")
            return
        # Keep historical partitions append-only. One pointer selects both the mapping and data.
        db.execute("SAVEPOINT release")
        try:
            db.execute(
                "INSERT INTO releases VALUES (?,?,?,?,?,?,?,?)",
                (
                    key,
                    batch["feed"],
                    state["base"],
                    now(),
                    dumps(state["mapping"]),
                    dumps(doc),
                    dumps(summarize(staged)),
                    state["lineage"]["revision"],
                ),
            )
            db.execute("INSERT INTO settled_import SELECT * FROM stage_import WHERE run=?", (key,))
            db.execute(
                "INSERT INTO feed_heads VALUES (?,?) ON CONFLICT(feed) DO UPDATE SET release=excluded.release",
                (batch["feed"], key),
            )
            # Compare the actual deployed SQL results with the new and all ancestor settlements.
            totals = {}
            transactions = {}
            for r in db.execute(
                """SELECT payload FROM references_in e JOIN feed_history h ON h.release=e.run
                    WHERE h.feed=? AND e.kind='ledger' AND e.revision=(SELECT MAX(revision) FROM references_in
                    WHERE run=e.run AND kind='ledger')""",
                (batch["feed"],),
            ):
                for item in json.loads(r[0])["rows"]:
                    if item["transaction_id"] in transactions:
                        raise ValueError("Duplicate identity in published history")
                    transactions[item["transaction_id"]] = item
                    values = totals.setdefault(item["merchant"], [0, 0, 0])
                    values[0] += 1
                    values[1] += item["amount_cents"]
                    values[2] += item["commission_cents"]
            # Resolve views in the validated plan order. SQL is fixed by the executor.
            queries = {
                "feed_revenue": (
                    "SELECT merchant,currency,transactions,revenue_cents FROM feed_revenue WHERE feed=?",
                    (0, 1),
                ),
                "feed_commissions": (
                    "SELECT merchant,currency,commission_cents FROM feed_commissions WHERE feed=?",
                    (2,),
                ),
                "feed_dashboard": (
                    "SELECT merchant,currency,transactions,revenue_cents,commission_cents FROM feed_dashboard WHERE feed=?",
                    (0, 1, 2),
                ),
            }
            for node in state["plan"]["order"]:
                if node == "vendor":
                    continue
                if node == "feed_transactions":
                    for row in db.execute(
                        f"SELECT {COLS} FROM feed_transactions WHERE feed=?", (batch["feed"],)
                    ):
                        if dict(row) != transactions.pop(row["transaction_id"], None):
                            raise ValueError("Published transaction mismatch")
                    if transactions:
                        raise ValueError("Missing transactions")
                    continue
                sql, indices = queries[node]
                expected = {
                    (merchant, "USD", *(values[i] for i in indices)) for merchant, values in totals.items()
                }
                for row in db.execute(sql, (batch["feed"],)):
                    if tuple(row) not in expected:
                        raise ValueError("Unexpected aggregate")
                    expected.remove(tuple(row))
                if expected:
                    raise ValueError("Missing aggregate")
        except (ValueError, sqlite3.Error, OverflowError):
            db.execute("ROLLBACK TO release")
            db.execute("RELEASE release")
            stop("Published view failed reconciliation. Prior version retained.")
            return
        db.execute("RELEASE release")
        state["published_at"] = now()
        state["postcheck"] = {
            "merchants": len(totals),
            "reconciled": True,
            "transactions": sum(v[0] for v in totals.values()),
        }
        audit(
            db,
            key,
            "Controller",
            "Published",
            "Verified each merchant against settlement inside the version switch.",
        )
        save(db, key, state, "published", "complete")

    def action(self, key, name, actor, note="", stage_hash=None):
        with self.store.connection(True) as db:
            job, state, batch, refs = read(db, key)
            status = job["status"]
            if name == "approve" and status == "review":
                if not stage_hash or stage_hash != approval_id(state):
                    raise Conflict("The review changed. Refresh before approving")
                state["approval"] = {"at": now(), "actor": actor, "note": note, "review_id": stage_hash}
                save(db, key, state, "queued", "publish")
            elif name == "reject" and status == "review":
                state["error"] = "Review rejected. " + note
                save(db, key, state, "held", "evidence")
            elif name == "resume" and status in ("failed", "held"):
                self.restart(db, key, state)
            elif name == "retry-local" and status in ("failed", "held") and state["mode"] != "local":
                state["mode"] = "local"
                self.restart(db, key, state)
            elif name == "rollback" and status == "published":
                if head(db, batch["feed"]).get("id") != key:
                    raise Conflict("Only the active release can be rolled back")
                db.execute("UPDATE feed_heads SET release=? WHERE feed=?", (state["base"], batch["feed"]))
                save(db, key, state, "rolled_back", "complete")
            elif name == "replay" and status == "published":
                output = execute(batch["rows"] * 2, state["mapping"])
                actual = [
                    dict(r) for r in db.execute(f"SELECT {COLS} FROM settled_import WHERE run=?", (key,))
                ]
                if (
                    not validate_rows(output, actual, True)["passed"]
                    or not validate_rows(output, refs["ledger"]["rows"], True)["passed"]
                ):
                    raise Conflict("Replay did not reproduce the published partition")
                state["replays"] += 1
                state["replay"] = {"deliveries": len(batch["rows"]) * 2, "unique": len(output), "new_rows": 0}
                save(db, key, state, status, job["stage"])
            else:
                raise Conflict("This operation is not available at the current checkpoint")
            audit(db, key, actor, name, note)

    def detail(self, key, export=False):
        with self.store.connection() as db:
            db.execute("BEGIN")
            job, state, batch, _refs = read(db, key)
            result = {
                **{k: job[k] for k in ("id", "updated", "status", "stage")},
                **state,
                "batch": {k: v for k, v in batch.items() if k != "rows"},
                "count": len(batch["rows"]),
                "active": head(db, batch["feed"]).get("id") == key,
                "review_id": approval_id(state) if job["status"] == "review" else None,
                "journal": [
                    dict(r) for r in db.execute("SELECT * FROM journal WHERE run=? ORDER BY seq", (key,))
                ],
                "sources": [
                    dict(r)
                    for r in db.execute(
                        "SELECT kind,revision,actor,created,fingerprint FROM references_in WHERE run=? ORDER BY created",
                        (key,),
                    )
                ],
            }
            if export:
                result.update(
                    {
                        "input": batch,
                        "reference_history": [
                            {**dict(r), "payload": json.loads(r["payload"])}
                            for r in db.execute(
                                "SELECT * FROM references_in WHERE run=? ORDER BY created", (key,)
                            )
                        ],
                        "staged": [
                            dict(r) for r in db.execute("SELECT * FROM stage_import WHERE run=?", (key,))
                        ],
                        "published": [
                            dict(r) for r in db.execute("SELECT * FROM settled_import WHERE run=?", (key,))
                        ],
                    }
                )
            return result

    def overview(self):
        with self.store.connection() as db:
            db.execute("BEGIN")
            feeds = []
            for item in db.execute("""SELECT feed, MAX(observed) latest, MAX(synthetic) synthetic
                                    FROM imports GROUP BY feed ORDER BY latest DESC"""):
                feed = item["feed"]
                current = head(db, feed)
                values = [dict(r) for r in db.execute("SELECT * FROM feed_dashboard WHERE feed=?", (feed,))]
                feeds.append(
                    {
                        **dict(item),
                        "active": current.get("id"),
                        "mapping": json.loads(current.get("mapping", "null")),
                        "dashboard": values,
                        "stale": time.time() - datetime.fromisoformat(item["latest"]).timestamp()
                        > 3600 * float(os.getenv("DRIFTGUARD_FRESH_HOURS", "24")),
                    }
                )
            return {
                "feeds": feeds,
                "agents": team.AGENTS,
                "lineage": lineage(db),
                "runs": [
                    dict(r)
                    for r in db.execute("""SELECT i.id,i.feed,i.batch,i.synthetic,i.created,j.status,j.stage,j.updated
                    FROM imports i JOIN jobs j USING(id) ORDER BY i.created DESC,i.rowid DESC""")
                ],
                "counts": dict(db.execute("SELECT status,count(*) FROM jobs GROUP BY status")),
                "worker": self.heartbeat(db),
                "inbox": bool(os.getenv("DRIFTGUARD_INBOX")),
                "llama": local_ai.available(),
                "issues": [
                    json.loads(r[0])
                    for r in db.execute(
                        "SELECT value FROM service_status WHERE key LIKE 'issue:%' ORDER BY rowid DESC LIMIT 8"
                    )
                ],
            }

    @staticmethod
    def heartbeat(db):
        row = db.execute("SELECT value FROM service_status WHERE key='worker'").fetchone()
        return {
            "last_seen": row[0] if row else None,
            "online": bool(row and time.time() - datetime.fromisoformat(row[0]).timestamp() < 90),
        }

    def watch(self):
        with self.store.connection(True) as db:
            db.execute("INSERT OR REPLACE INTO service_status VALUES ('worker',?)", (now(),))
            for row in db.execute(
                """SELECT feed, MAX(observed) latest FROM imports GROUP BY feed"""
            ).fetchall():
                identifier = "issue:stale:" + row["feed"]
                if time.time() - datetime.fromisoformat(row["latest"]).timestamp() > 3600 * float(
                    os.getenv("DRIFTGUARD_FRESH_HOURS", "24")
                ):
                    db.execute(
                        "INSERT OR REPLACE INTO service_status VALUES (?,?)",
                        (
                            identifier,
                            dumps({"source": row["feed"], "issue": "Feed overdue", "at": row["latest"]}),
                        ),
                    )
                else:
                    db.execute("DELETE FROM service_status WHERE key=?", (identifier,))
        path = os.getenv("DRIFTGUARD_INBOX")
        if not path:
            return
        root = Path(path)
        if not root.exists():
            return
        # Files are immutable inputs. Record success by content digest, never delete a user's file.
        for kind, schema in [("batch", Batch), ("declaration", Declaration), ("ledger", Ledger)]:
            directory = root / kind
            if directory.is_symlink():
                continue
            for file in sorted(directory.glob("*.json")):
                if file.is_symlink() or not file.is_file():
                    continue
                identifier = kind + "/" + file.name
                try:
                    if file.stat().st_size > 4_000_000:
                        raise ValueError("File size limit exceeded")
                    obj = json.loads(file.read_bytes())
                    marker = "import:" + identifier
                    fingerprint = digest(obj)
                    with self.store.connection() as db:
                        if db.execute(
                            "SELECT 1 FROM service_status WHERE key=? AND value=?", (marker, fingerprint)
                        ).fetchone():
                            continue
                    if kind == "batch":
                        msg = schema.model_validate(obj)
                        if msg.mode != "local":
                            raise Conflict("Automated inbox requires local mode")
                        self.submit(msg, "inbox/batch")
                    else:
                        with self.store.connection() as db:
                            match = db.execute(
                                "SELECT id FROM imports WHERE feed=? AND batch=?",
                                (obj["feed"], obj["batch_id"]),
                            ).fetchone()
                        if not match:
                            raise Conflict("Waiting for matching delivery")
                        self.attach(match[0], schema.model_validate(obj["data"]), "inbox/" + kind)
                    with self.store.connection(True) as db:
                        db.execute(
                            "INSERT OR REPLACE INTO service_status VALUES (?,?)", (marker, fingerprint)
                        )
                        db.execute("DELETE FROM service_status WHERE key=?", ("issue:" + identifier,))
                except (
                    ValueError,
                    OSError,
                    KeyError,
                    TypeError,
                    Conflict,
                    sqlite3.Error,
                    RecursionError,
                ) as exc:
                    with self.store.connection(True) as db:
                        issue = (
                            str(exc) if isinstance(exc, Conflict) else f"{type(exc).__name__} in inbox file"
                        )
                        db.execute(
                            "INSERT OR REPLACE INTO service_status VALUES (?,?)",
                            (
                                "issue:" + identifier,
                                dumps({"at": now(), "source": identifier, "issue": issue}),
                            ),
                        )


def approval_id(state):
    return digest(
        [
            state[k]
            for k in (
                "base",
                "stage_hash",
                "mapping",
                "declaration",
                "lineage",
                "plan",
                "alerts",
                "evidence_hash",
            )
        ]
        + [len(state["history"])]
    )
