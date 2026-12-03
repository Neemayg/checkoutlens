"""CheckoutLens report API (Phase 6; architecture §2, §6).

Read-only in Phase 6. Rules:
- every /v1 route needs the single admin token (MVP), compared in constant time;
  the app refuses to start without a token of at least 32 characters;
- routes take IDs only. No route accepts a URL, and nothing here starts a browser;
- an evidence image is served only if its file still hashes to the SHA-256
  recorded at capture, has not expired, and resolves inside the artefact root;
- a report that fails `report.problems` (banned wording, missing disclaimer, an
  observed finding without evidence) is not served.
"""

import hashlib
import hmac
import os
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from psycopg.rows import dict_row

from checkoutlens_core.constants import DISCLAIMER

from . import report as rpt

MIN_TOKEN_LEN = 32
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}


def create_app(dsn: str | None = None, artefact_root: Path | None = None,
               admin_token: str | None = None) -> FastAPI:
    dsn = dsn if dsn is not None else os.environ.get("DATABASE_URL", "")
    root = (artefact_root or Path(os.environ.get("CL_ARTEFACT_ROOT", "artefacts"))).resolve()
    token = admin_token if admin_token is not None else os.environ.get("CL_ADMIN_TOKEN", "")
    if len(token) < MIN_TOKEN_LEN:
        raise RuntimeError(f"CL_ADMIN_TOKEN must be set (at least {MIN_TOKEN_LEN} characters)")
    if not dsn:
        raise RuntimeError("DATABASE_URL must be set")
    expected = token.encode()

    app = FastAPI(title="CheckoutLens API", version=rpt.REPORT_VERSION,
                  docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def headers(request: Request, call_next: Callable[[Request], Any]) -> Response:
        resp: Response = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            resp.headers.setdefault(k, v)
        return resp

    def auth(request: Request) -> None:
        h = request.headers.get("authorization", "")
        scheme, _, given = h.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(given.encode(), expected):
            raise HTTPException(401, "missing or invalid token",
                                headers={"WWW-Authenticate": "Bearer"})

    def db() -> Iterator[psycopg.Connection[Any]]:
        with psycopg.connect(dsn) as conn:
            conn.read_only = True
            yield conn

    Conn = Annotated[psycopg.Connection[Any], Depends(db)]
    guarded = [Depends(auth)]

    def run_id(audit_id: str) -> str:
        try:
            return str(uuid.UUID(audit_id))
        except ValueError:
            raise HTTPException(404, "audit not found") from None

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/v1/audits", dependencies=guarded)
    def audits(conn: Conn, limit: int = 50) -> dict[str, Any]:
        limit = max(1, min(limit, 200))
        rows = conn.cursor(row_factory=dict_row).execute(
            """SELECT r.id::text AS audit_id, r.target_id, r.journey_id, r.scenario_id,
                      r.status, r.created_at, r.finished_at,
                      (SELECT count(*) FROM findings f WHERE f.run_id = r.id
                         AND f.attempt = r.completed_attempt
                         AND f.payload->>'status' = 'observed') AS observed,
                      (SELECT count(*) FROM guard_events g WHERE g.run_id = r.id
                         AND g.attempt = r.completed_attempt) AS guard_events
               FROM audit_runs r ORDER BY r.created_at DESC LIMIT %s""", (limit,)).fetchall()
        for r in rows:
            r["created_at"] = rpt.iso(r["created_at"])
            r["finished_at"] = rpt.iso(r["finished_at"])
        return {"audits": rows, "disclaimer": DISCLAIMER}

    def _report(conn: psycopg.Connection[Any], audit_id: str) -> dict[str, Any]:
        data = rpt.load_run(conn, run_id(audit_id))
        if data is None:
            raise HTTPException(404, "audit not found")
        report = rpt.assemble(data)
        bad = rpt.problems(report)
        if bad:
            # Fail closed: a report with banned wording or unsupported findings is
            # never shown. The reasons are internal; the caller gets a generic error.
            raise HTTPException(500, "report failed its wording and evidence checks")
        return report

    @app.get("/v1/audits/{audit_id}", dependencies=guarded)
    def audit(audit_id: str, conn: Conn) -> dict[str, Any]:
        r = _report(conn, audit_id)
        keys = ("report_version", "audit_id", "target", "journey", "scenario", "devices",
                "status", "failure_reason", "attempt", "created_at", "finished_at",
                "coverage", "disclaimer")
        out = {k: r[k] for k in keys}
        out["guard_events"] = r["guard_events"]["count"]
        out["summary"] = r["summary"]
        return out

    @app.get("/v1/audits/{audit_id}/report", dependencies=guarded)
    def report(audit_id: str, conn: Conn) -> dict[str, Any]:
        return _report(conn, audit_id)

    @app.get("/v1/audits/{audit_id}/guard-events", dependencies=guarded)
    def guard_events(audit_id: str, conn: Conn) -> dict[str, Any]:
        r = _report(conn, audit_id)
        return {"audit_id": r["audit_id"], **r["guard_events"]}

    @app.get("/v1/evidence/{evidence_id}", dependencies=guarded)
    def evidence(evidence_id: int, conn: Conn) -> Response:
        row = conn.cursor(row_factory=dict_row).execute(
            """SELECT e.sha256, e.artefact_path, a.sha256 AS art_sha256, a.expires_at
               FROM evidence e JOIN artefacts a ON a.path = e.artefact_path
               WHERE e.id = %s AND e.kind = 'screenshot_crop'""", (evidence_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "evidence image not found")
        if row["expires_at"] <= datetime.now(UTC):
            raise HTTPException(410, "evidence image has expired")
        path = (root / row["artefact_path"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise HTTPException(404, "evidence image not found")
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if not (hmac.compare_digest(digest, row["sha256"])
                and hmac.compare_digest(digest, row["art_sha256"])):
            raise HTTPException(409, "evidence image failed its integrity check")
        return Response(data, media_type="image/png",
                        headers={"X-Evidence-SHA256": digest,
                                 "Content-Disposition": "inline"})

    @app.exception_handler(psycopg.OperationalError)
    def db_down(_: Request, __: psycopg.OperationalError) -> JSONResponse:
        return JSONResponse({"detail": "database unavailable"}, status_code=503)

    return app
