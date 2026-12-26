"""Routes for people: signing in and out, their pasted bills, the accuracy try-outs and the admin
page. Kept apart from app.py, which owns the audit and evidence routes.

- A person reaches only their own bills. Someone else's bill answers 404, also for an admin.
- The admin page shows accounts, counts and problem reports. It never shows a bill, a shop's name or
  an amount from one.
"""

import secrets
import uuid
from collections.abc import Callable
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from checkoutlens_core.constants import DISCLAIMER
from checkoutlens_detect.confirm_shaming import SHAME_RE, _plain
from checkoutlens_extract.timers import parse_timer

from . import accounts, bills, seen
from . import report as rpt
from .accounts import FLOW_COOKIE, SESSION_COOKIE, SignInRefused, Viewer

BILL_DAYS = 30
MAX_BILLS = 500
MAX_PAISE = 10_000_000_00
UI_HOME = "/ui/#/check"


class KeyRequest(BaseModel):
    model_config = {"extra": "forbid"}
    key: str = Field(max_length=200)


class ReadRequest(BaseModel):
    model_config = {"extra": "forbid"}
    text: str = Field(max_length=bills.MAX_TEXT)


class BillLine(BaseModel):
    model_config = {"extra": "forbid"}
    label: str = Field(min_length=1, max_length=120)
    kind: bills.Kind
    paise: int = Field(ge=-MAX_PAISE, le=MAX_PAISE)


class BillRequest(BaseModel):
    model_config = {"extra": "forbid"}
    shop: str = Field(default="", max_length=60)
    lines: list[BillLine] = Field(min_length=1, max_length=bills.MAX_LINES)
    total_paise: int = Field(ge=0, le=MAX_PAISE)
    first_paise: int | None = Field(default=None, ge=0, le=MAX_PAISE)
    pages: list[seen.Page] = Field(default=[], max_length=seen.MAX_PAGES)


class PagesRequest(BaseModel):
    model_config = {"extra": "forbid"}
    pages: list[seen.Page] = Field(min_length=1, max_length=seen.MAX_PAGES)


class VerdictRequest(BaseModel):
    model_config = {"extra": "forbid"}
    verdict: Literal["right", "wrong"]
    note: str | None = Field(default=None, max_length=500)


class MessageRequest(BaseModel):
    model_config = {"extra": "forbid"}
    text: str = Field(min_length=1, max_length=300)


class AccessRequest(BaseModel):
    model_config = {"extra": "forbid"}
    active: bool


def _uuid(raw: str, what: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise HTTPException(404, f"{what} not found") from None


def add_routes(app: FastAPI, *, cfg: accounts.Settings, swap: accounts.Exchange,
               viewer: Callable[..., Viewer], check_key: Callable[[Request, str], None],
               db: Any, db_rw: Any, caller: Callable[[Request], str],
               wait_if_blocked: Callable[[str], None],
               count_failure: Callable[[str], None]) -> None:
    Conn = Annotated[psycopg.Connection[Any], Depends(db)]
    ConnRW = Annotated[psycopg.Connection[Any], Depends(db_rw)]
    Who = Annotated[Viewer, Depends(viewer)]

    def person(who: Who) -> uuid.UUID:
        if who.user_id is None:
            raise HTTPException(403, "sign in as a person to use this")
        return who.user_id

    def admin(who: Who) -> Viewer:
        if not who.admin:
            raise HTTPException(403, "only an admin can see this")
        return who

    Person = Annotated[uuid.UUID, Depends(person)]
    Admin = Annotated[Viewer, Depends(admin)]

    # ---------------- signing in ----------------

    def set_session(resp: Response, token: str) -> None:
        resp.set_cookie(SESSION_COOKIE, token, max_age=accounts.SESSION_DAYS * 86400, path="/",
                        httponly=True, samesite="strict", secure=cfg.secure)

    @app.get("/v1/me")
    def me(request: Request, conn: Conn) -> dict[str, Any]:
        token = request.cookies.get(SESSION_COOKIE, "")
        who = accounts.whose(conn, cfg, token) if token else None
        return {"user": {"name": who.name, "email": who.email, "admin": who.admin} if who else None,
                "sign_in": "google" if cfg.google else "key"}

    @app.post("/v1/session")
    def key_sign_in(body: KeyRequest, request: Request, response: Response,
                    conn: ConnRW) -> dict[str, str]:
        """The setup key opens the local owner account until Google sign-in is configured."""
        if cfg.google:
            raise HTTPException(403, "sign in with Google")
        check_key(request, body.key)
        token = accounts.open_session(conn, accounts.local_owner(conn))
        conn.commit()
        set_session(response, token)
        return {"status": "signed in"}

    @app.delete("/v1/session")
    def sign_out(request: Request, response: Response, who: Who, conn: ConnRW) -> dict[str, str]:
        accounts.close_session(conn, request.cookies.get(SESSION_COOKIE, ""))
        conn.commit()
        response.delete_cookie(SESSION_COOKIE, path="/")
        return {"status": "signed out"}

    @app.get("/auth/google/start")
    def google_start(request: Request) -> Response:
        if not cfg.google:
            return RedirectResponse("/ui/#/sign-in?problem=not_set_up", 303)
        if request.headers.get("host") != urlsplit(cfg.public_url).netloc:
            # The cookie must be set on the same address Google sends the person back to.
            return RedirectResponse(cfg.public_url + "/auth/google/start", 303)
        where, flow = accounts.begin(cfg)
        resp = RedirectResponse(where, 303)
        resp.set_cookie(FLOW_COOKIE, flow, max_age=accounts.FLOW_SECONDS, path="/auth/google",
                        httponly=True, samesite="lax", secure=cfg.secure)
        return resp

    @app.get(accounts.CALLBACK)
    def google_callback(request: Request, conn: ConnRW, code: str = "", state: str = "",
                        error: str = "") -> Response:
        # Each exchange makes us call Google, and anyone can start one, so failures are counted per
        # client address, apart from the setup key's own count.
        visitor = "google " + caller(request)
        asked: list[bool] = []

        def counted(form: dict[str, str]) -> dict[str, Any]:
            try:
                wait_if_blocked(visitor)
            except HTTPException:
                raise SignInRefused("too_many") from None
            asked.append(True)
            return swap(form)

        try:
            if error or not code:
                raise SignInRefused("cancelled")
            who = accounts.finish(cfg, request.cookies.get(FLOW_COOKIE, ""), state, code, counted)
            token = accounts.open_session(conn, accounts.remember(conn, cfg, who))
            conn.commit()
            resp = RedirectResponse(UI_HOME, 303)
            set_session(resp, token)
        except SignInRefused as e:
            conn.rollback()
            if asked:
                count_failure(visitor)
            resp = RedirectResponse(f"/ui/#/sign-in?problem={e.code}", 303)
        resp.delete_cookie(FLOW_COOKIE, path="/auth/google")
        return resp

    # ---------------- pasted bills ----------------

    @app.post("/v1/bills/read")
    def read_bill(body: ReadRequest, who: Person) -> dict[str, Any]:
        """What we can read in the pasted text. Nothing is stored or logged."""
        host = bills.link_host(body.text)
        if host:
            return {"link": host, "lines": [], "total_paise": None}
        return {"link": None, **bills.read(body.text)}

    @app.post("/v1/pages/read")
    def read_pages(body: PagesRequest, who: Person) -> dict[str, Any]:
        """What the pages read with the Chrome button show. Nothing is stored or logged."""
        return seen.read(body.pages)

    @app.post("/v1/bills", status_code=201)
    def save_bill(body: BillRequest, who: Person, conn: ConnRW) -> dict[str, Any]:
        n = conn.execute("SELECT count(*) FROM bill_checks WHERE user_id = %s", (who,)).fetchone()
        if n is not None and n[0] >= MAX_BILLS:
            raise HTTPException(429, "You have reached the limit of saved bills. "
                                     "Delete some first.")
        lines = [bills.Line(bills.clean(x.label) or "Unnamed line", x.kind,
                            -abs(x.paise) if x.kind == "discount" else x.paise)
                 for x in body.lines]
        result = bills.check(lines, body.total_paise, body.first_paise)
        # Worked out again here from the pages, so a saved result only ever holds our own sentences.
        also = seen.read(body.pages) if body.pages else {"noticed": [], "notes": []}
        result.update(noticed=also["noticed"], pages_read=len(body.pages))
        result["notes"] += also["notes"]
        if rpt.wording_problems(bills.authored(result) + seen.authored(also)):
            raise HTTPException(500, "the result failed its wording check")
        bid = uuid.uuid4()
        conn.execute(
            """INSERT INTO bill_checks (id, user_id, shop, result, total_paise, added_paise,
                                        expires_at)
               VALUES (%s, %s, %s, %s, %s, %s, now() + make_interval(days => %s))""",
            (bid, who, bills.clean(body.shop, 60) or "A shop", Jsonb(result), body.total_paise,
             result["added_paise"], BILL_DAYS))
        conn.commit()
        return {"bill_id": str(bid)}

    @app.get("/v1/bills")
    def my_bills(who: Person, conn: Conn) -> dict[str, Any]:
        rows = conn.cursor(row_factory=dict_row).execute(
            """SELECT id::text AS bill_id, shop, total_paise, added_paise, created_at,
                      result->>'headline' AS headline,
                      result->'first_paise' <> 'null'::jsonb AS compared,
                      jsonb_path_query_array(result, '$.concerns[*].label') AS added
               FROM bill_checks WHERE user_id = %s AND expires_at > now()
               ORDER BY created_at DESC LIMIT 500""", (who,)).fetchall()
        for r in rows:
            r["created_at"] = rpt.iso(r["created_at"])
        return {"bills": rows, "kept_days": BILL_DAYS, "disclaimer": DISCLAIMER}

    @app.get("/v1/bills/{bill_id}")
    def one_bill(bill_id: str, who: Person, conn: Conn) -> dict[str, Any]:
        row = conn.cursor(row_factory=dict_row).execute(
            """SELECT id::text AS bill_id, shop, result, created_at, expires_at, verdict
               FROM bill_checks WHERE id = %s AND user_id = %s AND expires_at > now()""",
            (_uuid(bill_id, "bill"), who)).fetchone()
        if row is None:
            raise HTTPException(404, "bill not found")
        return {"noticed": [], "pages_read": 0, **row["result"], "bill_id": row["bill_id"],
                "shop": row["shop"], "verdict": row["verdict"],
                "created_at": rpt.iso(row["created_at"]), "expires_at": rpt.iso(row["expires_at"]),
                "disclaimer": DISCLAIMER}

    @app.post("/v1/bills/{bill_id}/verdict")
    def judge(bill_id: str, body: VerdictRequest, who: Person, conn: ConnRW) -> dict[str, str]:
        note = bills.clean(body.note or "", 500) or None
        done = conn.execute("UPDATE bill_checks SET verdict = %s, verdict_note = %s, "
                            "verdict_at = now() WHERE id = %s AND user_id = %s",
                            (body.verdict, note, _uuid(bill_id, "bill"), who)).rowcount
        if not done:
            raise HTTPException(404, "bill not found")
        conn.commit()
        return {"verdict": body.verdict}

    @app.delete("/v1/bills/{bill_id}")
    def delete_bill(bill_id: str, who: Person, conn: ConnRW) -> dict[str, int]:
        n = conn.execute("DELETE FROM bill_checks WHERE id = %s AND user_id = %s",
                         (_uuid(bill_id, "bill"), who)).rowcount
        if not n:
            raise HTTPException(404, "bill not found")
        conn.commit()
        return {"deleted": n}

    @app.delete("/v1/bills")
    def delete_bills(who: Person, conn: ConnRW) -> dict[str, int]:
        n = conn.execute("DELETE FROM bill_checks WHERE user_id = %s", (who,)).rowcount
        conn.commit()
        return {"deleted": n}

    # ---------------- accuracy ----------------

    @app.post("/v1/accuracy/message")
    def try_message(body: MessageRequest, who: Who) -> dict[str, Any]:
        """Runs the same two wording rules the accuracy numbers were measured on. Not stored."""
        text = _plain(body.text)
        shame = SHAME_RE.search(text)
        timer = parse_timer(text)
        return {"shaming": shame.group(0) if shame else None, "countdown": timer is not None}

    @app.get("/v1/accuracy/bills")
    def bill_verdicts(who: Who, conn: Conn) -> dict[str, int]:
        """How many real bills people marked right or wrong. Two counts, nothing else."""
        got = dict(conn.execute("SELECT verdict, count(*) FROM bill_checks "
                                "WHERE verdict IS NOT NULL GROUP BY verdict").fetchall())
        return {"right": int(got.get("right", 0)), "wrong": int(got.get("wrong", 0))}

    # ---------------- admin ----------------

    @app.get("/v1/admin/overview")
    def overview(who: Admin, conn: Conn) -> dict[str, Any]:
        cur = conn.cursor(row_factory=dict_row)
        people = cur.execute(
            """SELECT u.id::text AS user_id, u.name, u.email, u.role, u.active, u.last_seen_at,
                      (SELECT count(*) FROM bill_checks b WHERE b.user_id = u.id) AS bills,
                      (SELECT count(*) FROM audit_runs r WHERE r.user_id = u.id) AS demos
               FROM users u ORDER BY u.last_seen_at DESC LIMIT 200""").fetchall()
        for p in people:
            p["last_seen_at"] = rpt.iso(p["last_seen_at"])
            p["you"] = p["user_id"] == str(who.user_id)
        week = cur.execute(
            """SELECT (SELECT count(*) FROM bill_checks
                        WHERE created_at > now() - interval '7 days') AS bills,
                      (SELECT count(*) FROM audit_runs WHERE created_at > now() - interval '7 days')
                        AS demos,
                      (SELECT count(*) FROM audit_runs WHERE created_at > now() - interval '7 days'
                        AND status IN ('failed', 'partial')) AS unfinished""").fetchone()
        queue = cur.execute(
            """SELECT count(*) AS waiting,
                      coalesce(extract(epoch FROM now() - min(created_at)), 0)::int AS oldest_s
               FROM jobs WHERE state = 'queued'""").fetchone()
        reports = cur.execute(
            """SELECT verdict_note AS note, verdict_at AS at FROM bill_checks
               WHERE verdict = 'wrong' ORDER BY verdict_at DESC LIMIT 50""").fetchall()
        for r in reports:
            r["at"] = rpt.iso(r["at"])
        return {"people": people, "week": week, "queue": queue, "reports": reports}

    @app.post("/v1/admin/users/{user_id}/access")
    def set_access(user_id: str, body: AccessRequest, who: Admin, conn: ConnRW) -> dict[str, bool]:
        uid = _uuid(user_id, "account")
        if uid == who.user_id:
            raise HTTPException(409, "You can't switch off your own account.")
        if not conn.execute("UPDATE users SET active = %s WHERE id = %s",
                            (body.active, uid)).rowcount:
            raise HTTPException(404, "account not found")
        if not body.active:
            conn.execute("DELETE FROM sessions WHERE user_id = %s", (uid,))
        conn.commit()
        return {"active": body.active}


def same_site(request: Request) -> bool:
    """A change made with a session cookie must come from our own page: it carries a header that
    another site's form or image cannot set, and the browser does not report a foreign origin."""
    if not secrets.compare_digest(request.headers.get("x-cl-request", ""), "1"):
        return False
    origin = request.headers.get("origin")
    return origin is None or urlsplit(origin).netloc == request.headers.get("host")
