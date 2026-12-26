"""CheckoutLens API and dashboard host (Phase 6 read routes, Phase 7 write routes + UI).

Rules:
- every /v1 route except /v1/me and signing in needs a signed-in person (accounts.py) or, for
  scripts, the setup key (CL_ADMIN_TOKEN) as a bearer token, compared in constant time; the app
  refuses to start without a key of at least 32 characters;
- a check belongs to the person who started it. Others get a 404; an admin can open any demo-shop
  check, never anyone's pasted bill (people.py);
- routes take IDs only. No route accepts a URL. Starting an audit only queues a
  job for the worker, and only for an enabled PatternLab target and a DEV scenario
  (held-out scenarios cannot be resolved; third-party targets are refused);
- an evidence image is served only if its file still hashes to the SHA-256
  recorded at capture, has not expired, and resolves inside the artefact root;
- a report that fails `report.problems` (banned wording, missing disclaimer, an
  observed finding without evidence) is not served;
- a review records a person's judgement; it never changes a finding. Review notes
  with banned wording are refused, so reports stay clean;
- the dashboard (/ui) is static files with no third-party code; it gets its own
  Content-Security-Policy (same-origin scripts and styles, no inline code).
"""

import hashlib
import hmac
import json
import logging
import os
import time
import uuid
from collections import deque
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from checkoutlens_core.constants import DISCLAIMER
from checkoutlens_worker import queue
from checkoutlens_worker.scenario_ids import SCENARIO_JOURNEY_ID

from . import accounts, bills, people, shop_names, story
from . import report as rpt
from .accounts import OPERATOR, SESSION_COOKIE, Viewer
from .clientip import client_key, parse_trusted
from .metrics import Metrics

MIN_TOKEN_LEN = 32
STATIC_DIR = Path(__file__).resolve().parent / "static"
Device = Literal["desktop_1366", "mobile_390"]
ALLOWED_DEVICES: tuple[Device, ...] = ("desktop_1366", "mobile_390")
MAX_QUEUED_PER_TARGET = 20
# Every request opens its own connection (no pool). These limits stop a stalled database from
# holding request threads for the OS TCP timeout (review REL-09).
DB_CONNECT_TIMEOUT_S = 5
DB_OPTIONS = ("-c statement_timeout=15000 -c lock_timeout=5000 "
              "-c idle_in_transaction_session_timeout=30000")
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=(), payment=(), usb=()",
}
UI_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; "
          "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
          "frame-ancestors 'none'")

ID = r"^[A-Za-z0-9_-]{1,64}$"


def shop_titles() -> dict[str, str]:
    """Scenario id -> plain name, for the demo shops an audit can be started on."""
    from checkoutlens_worker.patternlab_journeys import DEV_SCENARIOS
    return {s.id: shop_names.describe(s.patterns)["title"] for s in DEV_SCENARIOS}


class AuditRequest(BaseModel):
    model_config = {"extra": "forbid"}
    target_id: str = Field(pattern=ID)
    scenario_id: str = Field(pattern=ID)
    devices: list[Device] = Field(
        default_factory=lambda: list(ALLOWED_DEVICES), min_length=1, max_length=2)


class ReviewRequest(BaseModel):
    model_config = {"extra": "forbid"}
    decision: Literal["agree_observed", "disagree_false_positive", "needs_more_evidence"]
    note: str | None = Field(default=None, max_length=2000)


log = logging.getLogger("checkoutlens.api")
if not log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False


def log_request(request: Request, rid: str, status: int, started: float) -> None:
    """One JSON line per request. Only the method, the route template (never the real
    path, which holds IDs), the status and the timing: no headers, query string, body or
    token ever reach the log."""
    route = request.scope.get("route")
    log.info(json.dumps({
        "event": "request", "id": rid, "method": request.method,
        "route": getattr(route, "path", "unmatched"), "status": status,
        "ms": round((time.monotonic() - started) * 1000, 1)}))


AUTH_WINDOW_S = 60


def _route_of(request: Request) -> str:
    return str(getattr(request.scope.get("route"), "path", "unmatched"))


def create_app(dsn: str | None = None, artefact_root: Path | None = None,
               admin_token: str | None = None, max_failed_auth: int = 20,
               trusted_proxies: str | None = None, settings: accounts.Settings | None = None,
               swap: accounts.Exchange = accounts.exchange) -> FastAPI:
    dsn = dsn if dsn is not None else os.environ.get("DATABASE_URL", "")
    root = (artefact_root or Path(os.environ.get("CL_ARTEFACT_ROOT", "artefacts"))).resolve()
    token = admin_token if admin_token is not None else os.environ.get("CL_ADMIN_TOKEN", "")
    if len(token) < MIN_TOKEN_LEN:
        raise RuntimeError(f"CL_ADMIN_TOKEN must be set (at least {MIN_TOKEN_LEN} characters)")
    if not dsn:
        raise RuntimeError("DATABASE_URL must be set")
    expected = token.encode()
    cfg = settings or accounts.Settings.from_env()
    cfg.check()
    # Forwarded client addresses are believed only from these proxies (default: none).
    # A bad value stops start-up rather than silently trusting nothing or everything.
    trusted = parse_trusted(trusted_proxies if trusted_proxies is not None
                            else os.environ.get("CL_TRUSTED_PROXIES", ""))

    metrics = Metrics()
    app = FastAPI(title="CheckoutLens API", version=rpt.REPORT_VERSION,
                  docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def headers(request: Request, call_next: Callable[[Request], Any]) -> Response:
        rid = uuid.uuid4().hex[:16]
        started = time.monotonic()
        try:
            resp: Response = await call_next(request)
        except Exception:
            log_request(request, rid, 500, started)
            metrics.observe(_route_of(request), 500, time.monotonic() - started)
            raise
        log_request(request, rid, resp.status_code, started)
        metrics.observe(_route_of(request), resp.status_code, time.monotonic() - started)
        resp.headers["X-Request-ID"] = rid
        is_ui = request.url.path == "/ui" or request.url.path.startswith("/ui/")
        for k, v in SECURITY_HEADERS.items():
            if k == "Content-Security-Policy" and is_ui:
                v = UI_CSP
            elif k == "Cache-Control" and is_ui:
                v = "no-cache"      # our page files: kept, but always checked for newer ones
            resp.headers.setdefault(k, v)
        return resp

    failures: dict[str, deque[float]] = {}

    def check_key(request: Request, given: str) -> None:
        # The right key is always accepted and never counted (review SEC-10): the throttle exists
        # to slow guessing, and a correct guess needs no slowing. Wrong keys are counted per client
        # address; after `max_failed_auth` in the window further wrong keys get a 429. The address
        # is the TCP peer unless that peer is a trusted proxy (CL_TRUSTED_PROXIES); only then is
        # X-Forwarded-For read, from the right, so a spoofed prefix is ignored. This means clients
        # that share an address cannot lock the admin out.
        if hmac.compare_digest(given.encode(), expected):
            return
        who = caller(request)
        wait_if_blocked(who)
        count_failure(who)
        raise HTTPException(401, "missing or invalid token",
                            headers={"WWW-Authenticate": "Bearer"})

    def caller(request: Request) -> str:
        return client_key(request.client.host if request.client else None,
                          request.headers.get("x-forwarded-for"), trusted)

    def wait_if_blocked(who: str) -> None:
        now = time.monotonic()
        recent = failures.get(who)
        if recent is not None:
            while recent and now - recent[0] > AUTH_WINDOW_S:
                recent.popleft()
            if len(recent) >= max_failed_auth:
                metrics.throttled += 1
                raise HTTPException(429, "too many failed sign-ins; wait and try again",
                                    headers={"Retry-After": str(AUTH_WINDOW_S)})

    def count_failure(who: str) -> None:
        if len(failures) >= 1000 and who not in failures:
            failures.pop(next(iter(failures)))      # bounded memory
        failures.setdefault(who, deque()).append(time.monotonic())
        metrics.auth_failures += 1

    def auth(request: Request) -> Viewer:
        h = request.headers.get("authorization")
        if h is not None:                           # a script with the setup key
            scheme, _, given = h.partition(" ")
            check_key(request, given if scheme.lower() == "bearer" else "")
            return OPERATOR
        cookie = request.cookies.get(SESSION_COOKIE)
        if cookie:
            with connect() as conn:
                conn.read_only = True
                who = accounts.whose(conn, cfg, cookie)
            if who is not None:
                if request.method not in ("GET", "HEAD") and not people.same_site(request):
                    raise HTTPException(403, "this request did not come from CheckoutLens")
                return who
        raise HTTPException(401, "not signed in", headers={"WWW-Authenticate": "Bearer"})

    def connect() -> psycopg.Connection[Any]:
        """One connection per request, with limits so a stalled database cannot hold the
        threadpool for the operating system's TCP timeout (review REL-09)."""
        return psycopg.connect(dsn, connect_timeout=DB_CONNECT_TIMEOUT_S, options=DB_OPTIONS)

    def db() -> Iterator[psycopg.Connection[Any]]:
        with connect() as conn:
            conn.read_only = True
            yield conn

    def db_rw() -> Iterator[psycopg.Connection[Any]]:
        with connect() as conn:
            yield conn

    Conn = Annotated[psycopg.Connection[Any], Depends(db)]
    ConnRW = Annotated[psycopg.Connection[Any], Depends(db_rw)]
    Who = Annotated[Viewer, Depends(auth)]
    guarded = [Depends(auth)]

    def admin_only(who: Who) -> None:
        if not who.admin:
            raise HTTPException(403, "only an admin can see this")

    def visible(conn: psycopg.Connection[Any], rid: str, who: Viewer) -> str:
        """The run id if this viewer may see it. Someone else's check looks like a missing one."""
        row = conn.execute("SELECT user_id FROM audit_runs WHERE id = %s", (rid,)).fetchone()
        if row is None or not (who.admin or (row[0] is not None and row[0] == who.user_id)):
            raise HTTPException(404, "audit not found")
        return rid

    def run_id(audit_id: str) -> str:
        try:
            return str(uuid.UUID(audit_id))
        except ValueError:
            raise HTTPException(404, "audit not found") from None

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        # async and I/O-free on purpose: it runs on the event loop, not the threadpool the
        # database routes share, so a database problem cannot make the container look dead.
        return {"status": "ok"}

    @app.get("/metrics", dependencies=[Depends(admin_only)])
    def metrics_endpoint() -> Response:
        """Prometheus text format. Same bearer token as the rest of the API. The request
        counters are always rendered; if the database does not answer, the database gauges are
        left out and `checkoutlens_db_up` is 0 (review REL-09)."""
        try:
            with connect() as conn:
                conn.read_only = True
                cur = conn.cursor()
                jobs = dict(cur.execute(
                    "SELECT state, count(*) FROM jobs GROUP BY state").fetchall())
                runs = dict(cur.execute(
                    "SELECT status, count(*) FROM audit_runs GROUP BY status").fetchall())
                row = cur.execute("SELECT EXTRACT(EPOCH FROM now() - min(created_at)) FROM jobs "
                                  "WHERE state = 'queued'").fetchone()
                expired = cur.execute("SELECT count(*) FROM jobs WHERE state = 'leased' "
                                      "AND lease_until < now()").fetchone()
        except psycopg.Error:
            log.warning("metrics: database unavailable")
            return Response(metrics.render({}, {}, None, 0, db_up=False),
                            media_type="text/plain; version=0.0.4")
        text = metrics.render({str(k): int(v) for k, v in jobs.items()},
                              {str(k): int(v) for k, v in runs.items()},
                              float(row[0]) if row and row[0] is not None else None,
                              int(expired[0]) if expired else 0)
        return Response(text, media_type="text/plain; version=0.0.4")

    @app.get("/readyz")
    def readyz() -> JSONResponse:
        """Ready only if the database answers. The body never says why it failed."""
        try:
            with psycopg.connect(dsn, connect_timeout=3, options=DB_OPTIONS) as conn:
                conn.execute("SELECT 1")
        except Exception:
            log.warning("readyz: database unavailable")
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ready"})

    @app.get("/")
    def home() -> RedirectResponse:
        return RedirectResponse("/ui/", status_code=307)

    # ---------------- read routes ----------------

    @app.get("/v1/audits")
    def audits(conn: Conn, who: Who, limit: int = 50, everyone: bool = False) -> dict[str, Any]:
        """The viewer's own checks. An admin can ask for everyone's demo-shop checks."""
        limit = max(1, min(limit, 200))
        everything = who.user_id is None or (everyone and who.admin)
        rows = conn.cursor(row_factory=dict_row).execute(
            """SELECT r.id::text AS audit_id, r.target_id, r.journey_id, r.scenario_id,
                      r.devices, r.status, r.failure_reason, r.created_at, r.finished_at,
                      (SELECT count(*) FROM findings f WHERE f.run_id = r.id
                         AND f.attempt = r.completed_attempt
                         AND f.payload->>'status' = 'observed') AS observed,
                      (SELECT count(DISTINCT f.pattern) FROM findings f WHERE f.run_id = r.id
                         AND f.attempt = r.completed_attempt
                         AND f.payload->>'status' = 'observed') AS concerns,
                      (SELECT count(DISTINCT f.pattern) FROM findings f WHERE f.run_id = r.id
                         AND f.attempt = r.completed_attempt
                         AND f.payload->>'status' = 'not_evaluated') AS unsure,
                      (SELECT count(*) FROM guard_events g WHERE g.run_id = r.id
                         AND g.attempt = r.completed_attempt) AS guard_events
               FROM audit_runs r WHERE %s OR r.user_id = %s
               ORDER BY r.created_at DESC LIMIT %s""",
            (everything, who.user_id, limit)).fetchall()
        titles = shop_titles()
        for r in rows:
            r["created_at"] = rpt.iso(r["created_at"])
            r["finished_at"] = rpt.iso(r["finished_at"])
            r["devices"] = list(r["devices"])
            r["title"] = titles.get(r["scenario_id"] or "")
        return {"audits": rows, "disclaimer": DISCLAIMER}

    def _report(conn: psycopg.Connection[Any], audit_id: str, who: Viewer) -> dict[str, Any]:
        data = rpt.load_run(conn, visible(conn, run_id(audit_id), who))
        if data is None:
            raise HTTPException(404, "audit not found")
        report = rpt.assemble(data)
        if rpt.problems(report):
            # Fail closed: a report with banned wording or unsupported findings is
            # never shown. The reasons are internal; the caller gets a generic error.
            raise HTTPException(500, "report failed its wording and evidence checks")
        return report

    @app.get("/v1/audits/{audit_id}")
    def audit(audit_id: str, conn: Conn, who: Who) -> dict[str, Any]:
        r = _report(conn, audit_id, who)
        keys = ("report_version", "audit_id", "target", "journey", "scenario", "devices",
                "status", "failure_reason", "attempt", "created_at", "finished_at",
                "coverage", "disclaimer")
        out = {k: r[k] for k in keys}
        out["guard_events"] = r["guard_events"]["count"]
        out["summary"] = r["summary"]
        return out

    @app.get("/v1/audits/{audit_id}/report")
    def report(audit_id: str, conn: Conn, who: Who) -> dict[str, Any]:
        return _report(conn, audit_id, who)

    @app.get("/v1/audits/{audit_id}/guard-events")
    def guard_events(audit_id: str, conn: Conn, who: Who) -> dict[str, Any]:
        r = _report(conn, audit_id, who)
        return {"audit_id": r["audit_id"], **r["guard_events"]}

    def picture(row: dict[str, Any] | None, *hashes: str) -> Response:
        """A stored PNG, served only while it is unexpired and still matches its hashes."""
        if row is None:
            raise HTTPException(404, "evidence image not found")
        if row["expires_at"] <= datetime.now(UTC):
            raise HTTPException(410, "evidence image has expired")
        path = (root / row["path"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise HTTPException(404, "evidence image not found")
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if not all(hmac.compare_digest(digest, row[h]) for h in hashes):
            raise HTTPException(409, "evidence image failed its integrity check")
        return Response(data, media_type="image/png",
                        headers={"X-Evidence-SHA256": digest,
                                 "Content-Disposition": "inline"})

    @app.get("/v1/evidence/{evidence_id}")
    def evidence(evidence_id: int, conn: Conn, who: Who) -> Response:
        row = conn.cursor(row_factory=dict_row).execute(
            """SELECT e.sha256, a.path, a.sha256 AS art_sha256, a.expires_at,
                      e.run_id::text AS run_id
               FROM evidence e JOIN artefacts a ON a.path = e.artefact_path
               WHERE e.id = %s AND e.kind = 'screenshot_crop'""", (evidence_id,)).fetchone()
        if row is not None:
            visible(conn, row["run_id"], who)
        return picture(row, "sha256", "art_sha256")

    @app.get("/v1/pages/{picture_id}")
    def page_picture(picture_id: int, conn: Conn, who: Who) -> Response:
        """A whole-page screenshot. Personal fields were blacked out when it was taken."""
        row = conn.cursor(row_factory=dict_row).execute(
            """SELECT path, sha256, expires_at, run_id::text AS run_id FROM artefacts
               WHERE id = %s AND kind = 'screenshot'""", (picture_id,)).fetchone()
        if row is not None:
            visible(conn, row["run_id"], who)
        return picture(row, "sha256")

    @app.get("/v1/audits/{audit_id}/story")
    def audit_story(audit_id: str, conn: Conn, who: Who) -> dict[str, Any]:
        """The same audit in a shopper's words. It passes the report's checks first."""
        r = _report(conn, audit_id, who)
        cur = conn.cursor(row_factory=dict_row)
        steps = cur.execute(
            """SELECT device, idx, op, stage, redacted_url AS url, record AS snapshot
               FROM audit_steps WHERE run_id = %s AND attempt = %s ORDER BY device, idx""",
            (r["audit_id"], r["attempt"])).fetchall()
        images = {str(a["path"]): int(a["id"]) for a in cur.execute(
            """SELECT id, path FROM artefacts WHERE run_id = %s AND attempt = %s
               AND kind = 'screenshot' AND expires_at > now()""",
            (r["audit_id"], r["attempt"])).fetchall()}
        prog = cur.execute("SELECT progress FROM audit_runs WHERE id = %s",
                           (r["audit_id"],)).fetchone()
        sid = r["scenario"]["id"] if r["scenario"] else None
        out = story.tell(r, steps, images, shop_titles().get(sid or ""),
                         prog["progress"] if prog and r["status"] == "running" else None)
        if rpt.wording_problems(story.authored(out)):
            raise HTTPException(500, "report failed its wording and evidence checks")
        return out

    @app.get("/v1/targets", dependencies=guarded)
    def targets(conn: Conn) -> dict[str, Any]:
        rows = conn.cursor(row_factory=dict_row).execute(
            """SELECT id, name, kind, enabled FROM targets ORDER BY name""").fetchall()
        for t in rows:
            t["can_audit"] = bool(t["enabled"] and t["kind"] == "patternlab")
        return {"targets": rows}

    @app.get("/v1/patternlab/scenarios", dependencies=guarded)
    def scenarios() -> dict[str, Any]:
        # Dev scenarios only (load_scenarios' default never returns held-out ones).
        from checkoutlens_worker.patternlab_journeys import DEV_SCENARIOS
        return {"scenarios": [
            {"id": s.id, "name": s.name, "family": s.family, "patterns": dict(s.patterns),
             **shop_names.describe(s.patterns),
             "featured": (shop_names.FEATURED.index(s.name)
                          if s.name in shop_names.FEATURED else None)}
            for s in DEV_SCENARIOS]}

    @app.get("/v1/evaluations", dependencies=guarded)
    def evaluations(conn: Conn) -> dict[str, Any]:
        """The latest evaluation per split. Dev, held-out and real-world results are
        returned separately; there is no combined score."""
        rows = conn.cursor(row_factory=dict_row).execute(
            """SELECT DISTINCT ON (split) split, harness_version, detector_version, summary,
                      created_at
               FROM eval_runs ORDER BY split, created_at DESC""").fetchall()
        by_split = {r["split"]: {**r["summary"], "stored_at": rpt.iso(r["created_at"])}
                    for r in rows}
        splits = ("dev", "heldout", "heldout_b", "real_world")
        return {"splits": {s: by_split.get(s) for s in splits}, "disclaimer": DISCLAIMER}

    # ---------------- write routes ----------------

    @app.post("/v1/audits", status_code=202)
    def start_audit(body: AuditRequest, conn: ConnRW, who: Who,
                    idempotency_key: Annotated[str, Header(pattern=r"^[A-Za-z0-9_-]{8,128}$")]
                    ) -> dict[str, Any]:
        from checkoutlens_worker.patternlab_journeys import dev_scenario
        devices: list[str] = list(dict.fromkeys(body.devices))
        t = conn.execute("SELECT kind, enabled FROM targets WHERE id = %s",
                         (body.target_id,)).fetchone()
        if t is None:
            raise HTTPException(404, "target not found")
        if t[0] != "patternlab" or not t[1]:
            raise HTTPException(403, "only enabled PatternLab targets can be audited")
        try:
            dev_scenario(body.scenario_id)
        except LookupError:
            raise HTTPException(422, "unknown scenario") from None
        # One request per target at a time between the count and the insert, so the cap holds
        # under concurrent requests (review REL-11). The lock ends with the transaction.
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (body.target_id,))
        key = f"ui:{idempotency_key}" if who.user_id is None else \
            f"u:{who.user_id}:{idempotency_key}"    # one person's key never meets another's
        fingerprint = hashlib.sha256(json.dumps(
            [body.target_id, body.scenario_id, devices]).encode()).hexdigest()
        # A repeated request is answered from the first one, before the queue cap is consulted,
        # so retrying an accepted request never turns into a 429. The same key with a different
        # request is refused rather than quietly returning the earlier run.
        prior = conn.execute("SELECT id, status, request_hash FROM audit_runs "
                             "WHERE idempotency_key = %s", (key,)).fetchone()
        if prior is not None:
            if prior[2] is not None and prior[2] != fingerprint:
                raise HTTPException(409, "this Idempotency-Key was already used for a different "
                                         "request; use a new key")
            conn.commit()
            return {"audit_id": str(prior[0]), "status": prior[1]}
        queued = conn.execute(
            "SELECT count(*) FROM jobs WHERE target_id = %s AND state IN ('queued', 'leased')",
            (body.target_id,)).fetchone()
        if queued is not None and queued[0] >= MAX_QUEUED_PER_TARGET:
            raise HTTPException(429, "too many audits queued for this target")
        try:
            rid = queue.enqueue(conn, target_id=body.target_id, journey_id=SCENARIO_JOURNEY_ID,
                                journey_version=1, devices=devices, idempotency_key=key,
                                scenario_id=body.scenario_id, request_hash=fingerprint,
                                user_id=who.user_id)
        except queue.IdempotencyMismatch:
            raise HTTPException(409, "this Idempotency-Key was already used for a different "
                                     "request; use a new key") from None
        status = conn.execute("SELECT status FROM audit_runs WHERE id = %s", (rid,)).fetchone()
        conn.commit()
        return {"audit_id": str(rid), "status": status[0] if status else "queued"}

    @app.post("/v1/findings/{finding_id}/reviews", status_code=201)
    def add_review(finding_id: int, body: ReviewRequest, conn: ConnRW,
                   who: Who) -> dict[str, Any]:
        reviewer = "admin" if who.admin else "shopper"
        note = bills.plain(body.note or "").strip() or None
        if note and rpt.WORD_RE.search(note):
            raise HTTPException(422, "the note uses wording reports never contain "
                                     "(legal conclusions); describe what the evidence shows")
        f = conn.execute("SELECT run_id, fingerprint FROM findings WHERE id = %s",
                         (finding_id,)).fetchone()
        if f is None:
            raise HTTPException(404, "finding not found")
        visible(conn, str(f[0]), who)
        row = conn.execute(
            """INSERT INTO reviews (run_id, finding_fingerprint, reviewer, decision, note)
               VALUES (%s, %s, %s, %s, %s) RETURNING id, created_at""",
            (f[0], f[1], reviewer, body.decision, note)).fetchone()
        conn.commit()
        if row is None:
            raise HTTPException(500, "review was not stored")
        return {"review_id": f"rev_{row[0]}", "finding_id": f"fnd_{finding_id}",
                "reviewer": reviewer, "decision": body.decision, "note": note,
                "created_at": rpt.iso(row[1])}

    @app.exception_handler(psycopg.OperationalError)
    def db_down(_: Request, __: psycopg.OperationalError) -> JSONResponse:
        return JSONResponse({"detail": "database unavailable"}, status_code=503)

    @app.exception_handler(RequestValidationError)
    def refused(_: Request, exc: RequestValidationError) -> JSONResponse:
        """What was wrong and where, without sending back what was typed."""
        return JSONResponse({"detail": [
            {"type": e["type"], "msg": bills.plain(e["msg"]),
             "loc": [bills.plain(x) if isinstance(x, str) else x for x in e["loc"]]}
            for e in exc.errors()]}, status_code=422)

    people.add_routes(app, cfg=cfg, swap=swap, viewer=auth, check_key=check_key, db=db, db_rw=db_rw,
                      caller=caller, wait_if_blocked=wait_if_blocked, count_failure=count_failure)

    # ---------------- dashboard ----------------
    app.mount("/ui", StaticFiles(directory=STATIC_DIR, html=True), name="ui")

    return app
