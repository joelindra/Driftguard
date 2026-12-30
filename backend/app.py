import hashlib
import io
import json
import os
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from backend.benchmark import run_benchmark
from backend.domain import CONTRACT, SCENARIOS, lineage
from backend.engine import Conflict, Engine
from backend.feeds import RIGHTS, identities, identify, routes
from backend.operations import Operations
from backend.worker import Worker
from backend.store import Store, now

ROOT = Path(__file__).resolve().parent.parent


class CreateIncident(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["unit_drift", "schema_drift", "ambiguous"]
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")
    mode: Literal["deterministic", "openai"] = "deterministic"
    fault: Literal["none", "worker_crash", "tool_timeout"] = "none"


class Attestation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unit: Literal["major", "minor"]
    note: str = Field(min_length=20, max_length=2000)


def create_app(db_path=None, start_worker=True):
    store = Store(db_path or os.getenv("DRIFTGUARD_DB", str(ROOT / "data" / "driftguard.sqlite3")))
    engine = Engine(store, interval=float(os.getenv("DRIFTGUARD_STEP_SECONDS", "0.65")))
    api_token = os.getenv("DRIFTGUARD_API_TOKEN", "")
    accounts = identities(api_token)
    ops = Operations(store)
    worker = Worker(ops, engine)
    embedded = start_worker and os.getenv("DRIFTGUARD_WORKER", "embedded") != "external"

    @asynccontextmanager
    async def lifespan(_app):
        if embedded:
            worker.start()
        yield
        if embedded:
            worker.stop()

    app = FastAPI(title="DRIFTGUARD", version="2.0.0", description="Imported USD feeds with independent settlement, versioned recovery and an isolated simulator.", lifespan=lifespan)
    app.state.store, app.state.engine = store, engine
    app.state.ops = ops
    app.include_router(routes(ops))
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["GET", "POST"], allow_headers=["Content-Type", "Authorization"])

    @app.middleware("http")
    async def access_boundary(request: Request, call_next):
        if request.url.path.startswith("/api/") and request.url.path != "/api/health":
            request.state.user = identify(request, accounts)
            if not request.state.user:
                return JSONResponse({"detail": "A valid workspace access token is required"}, status_code=401)
            if not request.url.path.startswith("/api/feeds"):
                permission = "read" if request.method in ("GET","HEAD") else "simulate"
                if permission not in RIGHTS[request.state.user[1]]:
                    return JSONResponse({"detail":"Insufficient access"},status_code=403)
            if int(request.headers.get("content-length") or 0) > 5_000_000:
                return JSONResponse({"detail":"Request exceeds 5 MB"},status_code=413)
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                origin = request.headers.get("origin")
                if origin:
                    parsed = urlparse(origin)
                    allowed = {str(request.base_url).rstrip("/"), "http://localhost:5173", "http://127.0.0.1:5173"}
                    if origin not in allowed or parsed.scheme not in ("http", "https"):
                        return JSONResponse({"detail": "Cross-origin mutation rejected"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(Conflict)
    async def conflict_handler(_request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(KeyError)
    async def missing_handler(_request, _exc):
        return JSONResponse({"detail": "Incident not found"}, status_code=404)

    @app.get("/api/health")
    def health():
        with store.connection() as db:
            db.execute("SELECT 1").fetchone()
            live = ops.heartbeat(db)["online"]
        return {"status": "ok", "service": "driftguard", "version": "2.0.0", "worker_running": live, "auth_required": bool(accounts)}

    @app.get("/api/overview")
    def overview():
        return {**store.overview(), "lineage": lineage(), "scenarios": [{"id": k, **v} for k, v in SCENARIOS.items()],
                "openai_available": bool(os.getenv("OPENAI_API_KEY") and os.getenv("OPENAI_MODEL")),
                "contract": CONTRACT, "at": now()}

    @app.post("/api/incidents", status_code=201)
    def create(body: CreateIncident):
        if body.mode == "openai" and not (os.getenv("OPENAI_API_KEY") and os.getenv("OPENAI_MODEL")):
            raise HTTPException(422, "OpenAI mode requires OPENAI_API_KEY and OPENAI_MODEL on the server")
        return engine.create(body.scenario, body.idempotency_key, body.mode, body.fault)

    @app.get("/api/incidents/{incident_id}")
    def incident(incident_id: str):
        return store.incident(incident_id)

    @app.post("/api/incidents/{incident_id}/resume")
    def resume(incident_id: str):
        return engine.resume(incident_id)

    @app.post("/api/incidents/{incident_id}/replay")
    def replay(incident_id: str):
        return engine.replay(incident_id)

    @app.post("/api/incidents/{incident_id}/rollback")
    def rollback(incident_id: str):
        return engine.rollback(incident_id)

    @app.post("/api/incidents/{incident_id}/attest")
    def attest(incident_id: str, body: Attestation):
        if len(body.note.strip()) < 20:
            raise HTTPException(422, "Provide at least 20 non-padding characters of source evidence")
        return engine.attest(incident_id, body.unit, body.note.strip())

    @app.get("/api/incidents/{incident_id}/evidence")
    def evidence(incident_id: str):
        incident = store.incident(incident_id)
        files = {
            "incident.json": incident,
            "business-contract.json": CONTRACT,
            "source-evidence.json": incident["evidence"],
            "raw-batch.json": incident["raw"],
            "independent-settlement-ledger.json": incident["ledger"],
            "candidates-and-validation.json": incident["candidates"],
            "audit-trail.json": incident["events"],
            "lineage.json": lineage(),
            "before-after.json": {"before": incident["before_summary"], "expected": incident["expected_summary"], "after": incident.get("after_summary")},
        }
        encoded = {name: json.dumps(value, indent=2, ensure_ascii=False).encode() for name, value in files.items()}
        for candidate in incident["candidates"]:
            encoded[f"patches/{candidate['id']}.sql"] = candidate["sql"].encode()
        manifest = {"incident_id": incident_id, "generated_at": now(), "synthetic": True,
                    "scope": CONTRACT["scope"], "integrity": "SHA-256 checksums detect file changes; this bundle is not digitally signed.",
                    "files": {name: hashlib.sha256(content).hexdigest() for name, content in encoded.items()}}
        encoded["manifest.json"] = json.dumps(manifest, indent=2).encode()
        encoded["README.txt"] = b"DRIFTGUARD evidence bundle. All vendor documents, input data and settlement records are synthetic. SQL files explain restricted mappings; the Decimal interpreter executes them. Passing checks proves only these supplied contracts and cases. The manifest provides checksums, not authenticity."
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, content in encoded.items():
                archive.writestr(name, content)
        return Response(buffer.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="driftguard-{incident_id}-evidence.zip"'})

    @app.post("/api/benchmark")
    def benchmark():
        return run_benchmark()

    if (ROOT / "dist" / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=ROOT / "dist" / "assets"), name="assets")

    @app.get("/favicon.svg", include_in_schema=False)
    def favicon():
        return FileResponse(ROOT / "public" / "favicon.svg")

    @app.get("/", include_in_schema=False)
    def frontend():
        if (ROOT / "dist" / "index.html").is_file():
            return FileResponse(ROOT / "dist" / "index.html")
        return JSONResponse({"message": "API ready. Run npm install && npm run dev for the dashboard, or npm run build to serve it here.", "docs": "/docs"})

    return app
