import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from backend.domain import fixture, summarize


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def dumps(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


class Store:
    def __init__(self, path: str):
        self.path = str(Path(path).resolve())
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @contextmanager
    def connection(self, write=False):
        connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=10000")
        try:
            if write:
                connection.execute("BEGIN IMMEDIATE")
            yield connection
            if write:
                connection.commit()
        except BaseException:
            if write:
                connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self):
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS incidents (
              id TEXT PRIMARY KEY, idempotency_key TEXT UNIQUE NOT NULL,
              scenario TEXT NOT NULL, status TEXT NOT NULL, stage TEXT NOT NULL,
              created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
              payload TEXT NOT NULL, lease_token TEXT, lease_until REAL NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS events (
              seq INTEGER PRIMARY KEY AUTOINCREMENT, incident_id TEXT NOT NULL REFERENCES incidents(id),
              at TEXT NOT NULL, role TEXT NOT NULL, level TEXT NOT NULL, message TEXT NOT NULL, data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS versions (
              id TEXT PRIMARY KEY, parent_id TEXT REFERENCES versions(id), incident_id TEXT UNIQUE REFERENCES incidents(id),
              created_at TEXT NOT NULL, summary TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS version_rows (
              version_id TEXT NOT NULL REFERENCES versions(id), batch_id TEXT NOT NULL, transaction_id TEXT NOT NULL,
              amount_cents INTEGER NOT NULL, commission_cents INTEGER NOT NULL, currency TEXT NOT NULL, merchant TEXT NOT NULL,
              PRIMARY KEY(version_id, transaction_id)
            );
            CREATE TABLE IF NOT EXISTS staging_rows (
              incident_id TEXT NOT NULL REFERENCES incidents(id), transaction_id TEXT NOT NULL,
              amount_cents INTEGER NOT NULL, commission_cents INTEGER NOT NULL, currency TEXT NOT NULL, merchant TEXT NOT NULL,
              PRIMARY KEY(incident_id, transaction_id)
            );
            CREATE TABLE IF NOT EXISTS raw_events (
              incident_id TEXT NOT NULL REFERENCES incidents(id), delivery_seq INTEGER NOT NULL,
              payload TEXT NOT NULL, PRIMARY KEY(incident_id, delivery_seq)
            );
            CREATE TABLE IF NOT EXISTS settlement_ledger (
              incident_id TEXT NOT NULL REFERENCES incidents(id), transaction_id TEXT NOT NULL,
              payload TEXT NOT NULL, PRIMARY KEY(incident_id, transaction_id)
            );
            CREATE TABLE IF NOT EXISTS source_documents (
              incident_id TEXT NOT NULL REFERENCES incidents(id), evidence_id TEXT NOT NULL,
              payload TEXT NOT NULL, PRIMARY KEY(incident_id, evidence_id)
            );
            CREATE TRIGGER IF NOT EXISTS raw_events_no_update BEFORE UPDATE ON raw_events BEGIN SELECT RAISE(ABORT,'Immutable source records'); END;
            CREATE TRIGGER IF NOT EXISTS raw_events_no_delete BEFORE DELETE ON raw_events BEGIN SELECT RAISE(ABORT,'Immutable source records'); END;
            CREATE TRIGGER IF NOT EXISTS settlement_no_update BEFORE UPDATE ON settlement_ledger BEGIN SELECT RAISE(ABORT,'Immutable settlement ledger'); END;
            CREATE TRIGGER IF NOT EXISTS settlement_no_delete BEFORE DELETE ON settlement_ledger BEGIN SELECT RAISE(ABORT,'Immutable settlement ledger'); END;
            CREATE TRIGGER IF NOT EXISTS documents_no_update BEFORE UPDATE ON source_documents BEGIN SELECT RAISE(ABORT,'Immutable source documents'); END;
            CREATE TRIGGER IF NOT EXISTS documents_no_delete BEFORE DELETE ON source_documents BEGIN SELECT RAISE(ABORT,'Immutable source documents'); END;
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS incident_queue ON incidents(status, lease_until, created_at);
            CREATE INDEX IF NOT EXISTS event_incident ON events(incident_id, seq);
            CREATE VIEW IF NOT EXISTS transactions AS
              SELECT r.* FROM version_rows r JOIN settings s ON s.key='active_version' AND s.value=r.version_id;
            CREATE VIEW IF NOT EXISTS revenue AS
              SELECT merchant, currency, SUM(amount_cents) AS revenue_cents, COUNT(*) AS transaction_count
              FROM transactions GROUP BY merchant, currency;
            CREATE VIEW IF NOT EXISTS commissions AS
              SELECT merchant, currency, SUM(commission_cents) AS commission_cents
              FROM transactions GROUP BY merchant, currency;
            CREATE VIEW IF NOT EXISTS dashboard AS
              SELECT r.*, c.commission_cents FROM revenue r JOIN commissions c USING(merchant,currency);
            """)
        with self.connection(write=True) as db:
            # Additive migration for an existing workspace created before source-table separation.
            for row in db.execute("SELECT id,payload FROM incidents WHERE id NOT IN (SELECT DISTINCT incident_id FROM raw_events)").fetchall():
                self.insert_sources(db, row["id"], json.loads(row["payload"]))
            if not db.execute("SELECT 1 FROM settings WHERE key='active_version'").fetchone():
                rows = fixture("unit_drift", "SEED")["ledger"]
                db.execute("INSERT INTO versions VALUES (?,NULL,NULL,?,?)", ("v000-baseline", now(), dumps(summarize(rows))))
                self.insert_rows(db, "v000-baseline", "SEED", rows)
                db.execute("INSERT INTO settings VALUES ('active_version',?)", ("v000-baseline",))

    @staticmethod
    def insert_sources(db, incident_id, sample):
        db.executemany("INSERT INTO raw_events VALUES (?,?,?)", [(incident_id, i, dumps(row)) for i, row in enumerate(sample["raw"])])
        db.executemany("INSERT INTO settlement_ledger VALUES (?,?,?)", [(incident_id, row["transaction_id"], dumps(row)) for row in sample["ledger"]])
        db.executemany("INSERT INTO source_documents VALUES (?,?,?)", [(incident_id, e["id"], dumps(e)) for e in sample["evidence"] if e["kind"] != "human_attestation"])

    def sources(self, incident_id):
        with self.connection() as db:
            return {
                "raw": [json.loads(r[0]) for r in db.execute("SELECT payload FROM raw_events WHERE incident_id=? ORDER BY delivery_seq", (incident_id,))],
                "ledger": [json.loads(r[0]) for r in db.execute("SELECT payload FROM settlement_ledger WHERE incident_id=? ORDER BY transaction_id", (incident_id,))],
                "evidence": [json.loads(r[0]) for r in db.execute("SELECT payload FROM source_documents WHERE incident_id=? ORDER BY evidence_id", (incident_id,))],
            }

    @staticmethod
    def insert_rows(db, version, batch, rows):
        db.executemany("INSERT INTO version_rows VALUES (?,?,?,?,?,?,?)", [
            (version, batch, r["transaction_id"], r["amount_cents"], r["commission_cents"], r["currency"], r["merchant"]) for r in rows])

    @staticmethod
    def event(db, incident_id, role, message, level="info", data=None):
        db.execute("INSERT INTO events(incident_id,at,role,level,message,data) VALUES (?,?,?,?,?,?)",
                   (incident_id, now(), role, level, message, dumps(data or {})))

    def incident(self, incident_id):
        with self.connection() as db:
            row = db.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
            if not row:
                raise KeyError(incident_id)
            result = {k: row[k] for k in ("id", "scenario", "status", "stage", "created_at", "updated_at")}
            result.update(json.loads(row["payload"]))
            result["events"] = [{**dict(e), "data": json.loads(e["data"])} for e in db.execute("SELECT * FROM events WHERE incident_id=? ORDER BY seq", (incident_id,))]
            return result

    def save(self, db, incident_id, status, stage, payload):
        db.execute("UPDATE incidents SET status=?,stage=?,payload=?,updated_at=?,lease_token=NULL,lease_until=0 WHERE id=?",
                   (status, stage, dumps(payload), now(), incident_id))

    @staticmethod
    def active(db):
        return db.execute("SELECT value FROM settings WHERE key='active_version'").fetchone()[0]

    def overview(self):
        with self.connection() as db:
            # One read transaction keeps pointer, rows, and summaries on the same snapshot.
            db.execute("BEGIN")
            active = self.active(db)
            rows = [dict(r) for r in db.execute("SELECT * FROM transactions ORDER BY transaction_id")]
            incidents = []
            for r in db.execute("SELECT * FROM incidents ORDER BY created_at DESC"):
                payload = json.loads(r["payload"])
                incidents.append({k: r[k] for k in ("id", "scenario", "status", "stage", "created_at", "updated_at")} | {
                    "title": payload["title"], "severity": payload["severity"], "candidate_count": len(payload.get("candidates", [])),
                    "duration_ms": payload.get("duration_ms"), "mode": payload["mode"], "replays": payload.get("replays", 0)})
            versions = [{**dict(v), "summary": json.loads(v["summary"]), "active": v["id"] == active} for v in db.execute("SELECT * FROM versions ORDER BY created_at DESC")]
            return {"active_version": active, "business": summarize(rows), "incidents": incidents, "versions": versions,
                    "active_rows": rows, "synthetic": True}
