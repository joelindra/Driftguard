"""REST boundary and operator permissions for the feed workspace."""

import io
import json
import os
import secrets
import zipfile
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field

from backend.contracts import Batch, Declaration, Ledger, Strict, digest
from backend.domain import CONTRACT
from backend.engine import Conflict
from backend.store import dumps, now

RIGHTS = {
    "admin": {"read", "import", "settle", "review", "export", "execute", "simulate"},
    "operator": {"read", "import", "execute", "simulate"},
    "settlement": {"settle"},
    "reviewer": {"read", "settle", "review", "export"},
    "viewer": {"read"},
}


def identities(token):
    accounts = json.loads(os.getenv("DRIFTGUARD_ACCOUNTS") or "{}")
    if token:
        accounts["workspace-admin"] = {"token": token, "role": "admin"}
    compiled = {}
    for name, config in accounts.items():
        key = config["token"]
        if (
            not name.strip()
            or config["role"] not in RIGHTS
            or len(key) < 24
            or not key.isascii()
            or key in compiled
        ):
            raise RuntimeError("Use distinct ASCII credentials of at least 24 characters and a defined role")
        compiled[key] = (name, config["role"])
    if os.getenv("DRIFTGUARD_ENV") == "production" and not compiled:
        raise RuntimeError("Production requires named credentials or DRIFTGUARD_API_TOKEN")
    return compiled


def identify(request, accounts):
    if not accounts:
        return "local-operator", "admin"
    token = request.headers.get("authorization", "").encode()
    for secret, user in accounts.items():
        if secrets.compare_digest(token, ("Bearer " + secret).encode()):
            return user
    return None


def allow(req, action):
    name, role = req.state.user
    if action not in RIGHTS[role]:
        raise HTTPException(403, "This account cannot perform that operation")
    return name


class Decision(Strict):
    note: str = Field(default="", max_length=1000)
    review_id: str | None = None


class Evidence(Strict):
    declaration: Declaration
    ledger: Ledger


def routes(ops):
    api = APIRouter(prefix="/api/feeds", tags=["Imported feeds"])

    @api.get("")
    def overview(request: Request):
        actor = allow(request, "read")
        role = request.state.user[1]
        return {**ops.overview(), "user": actor, "role": role, "rights": sorted(RIGHTS[role])}

    @api.post("/batches", status_code=201)
    def submit(body: Batch, request: Request):
        key = ops.submit(body, allow(request, "import"))
        return {"id": key}

    @api.post("/{key}/ledger")
    def ledger(key: str, body: Ledger, request: Request):
        ops.attach(key, body, allow(request, "settle"))
        return {"id": key}

    @api.post("/{key}/references")
    def references(key: str, body: Evidence, request: Request):
        actor = allow(request, "review")
        allow(request, "settle")
        ops.attach(key, body.ledger, actor, declaration=body.declaration)
        return {"id": key}

    @api.post("/{key}/declaration")
    def contract(key: str, body: Declaration, request: Request):
        ops.attach(key, body, allow(request, "review"))
        return {"id": key}

    @api.get("/{key}")
    def details(key: str, request: Request):
        allow(request, "read")
        return ops.detail(key)

    @api.post("/{key}/actions/{name}")
    def act(
        key: str,
        name: Literal["approve", "reject", "rollback", "resume", "replay", "retry-local"],
        body: Decision,
        request: Request,
    ):
        privileged = name in ("approve", "rollback", "reject")
        actor = allow(request, "review" if privileged else "execute")
        if privileged and len(body.note) < 8:
            raise Conflict("Record the reason for this decision (at least eight characters)")
        ops.action(key, name, actor, body.note, body.review_id)
        return ops.detail(key)

    @api.get("/{key}/evidence")
    def evidence(key: str, request: Request):
        allow(request, "export")
        data = ops.detail(key, export=True)
        files = {
            "run.json": data,
            "source.json": data["input"],
            "references.json": data["reference_history"],
            "contract.json": {
                **CONTRACT,
                "scope": "USD commerce feed, recorded delivery and generated probes only",
            },
            "mapping.json": data.get("mapping"),
            "before-after.json": {
                "previous_release": data.get("base"),
                "previous_mapping": data.get("previous_mapping"),
                "previous_transform_on_this_batch": data.get("baseline"),
                "validated_batch": data.get("summary"),
                "published_at": data.get("published_at"),
                "full_release_reconciliation": data.get("postcheck"),
                "is_current_head": data["active"],
                "status": data["status"],
            },
            "attempts.json": data.get("attempts", []),
            "timeline.json": data["journal"],
            "published.json": data["published"],
            "stage.json": data["staged"],
            "lineage.json": data.get("lineage"),
            "agents.json": data["trace"],
        }
        manifest = {
            "at": now(),
            "synthetic": data["batch"]["synthetic"],
            "algorithm": "SHA-256 of canonical JSON (sort_keys, compact UTF-8)",
            "checksums": {k: digest(v) for k, v in files.items()},
        }
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for k, v in files.items():
                archive.writestr(
                    k, json.dumps(v, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
                )
            archive.writestr("manifest.json", dumps(manifest))
        return Response(
            out.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{key}.zip"'},
        )

    return api
