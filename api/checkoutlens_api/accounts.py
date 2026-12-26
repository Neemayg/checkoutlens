"""People: Google sign-in, sessions and who may do what.

- Sign-in is Google's authorization-code flow with PKCE, a state and a nonce. No password is ever
  asked for or stored. Only addresses the operator listed can come in (CL_ADMIN_EMAILS,
  CL_ALLOWED_EMAILS); everyone else is turned away and nothing about them is stored.
- The ID token comes straight from Google's token endpoint over TLS, in answer to our own request,
  so its issuer is authenticated by TLS (OpenID Connect Core 3.1.3.7). Issuer, audience, expiry,
  nonce and a verified address are still checked.
- A session is a random cookie. The database keeps only its SHA-256.
- Until Google is configured, the setup key (CL_ADMIN_TOKEN) opens one local owner account. Once it
  is configured the key no longer signs anyone in, and the first admin takes that account over.
"""

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import psycopg

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 (an address, not a secret)
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
CALLBACK = "/auth/google/callback"
SESSION_COOKIE = "cl_session"
FLOW_COOKIE = "cl_signin"
SESSION_DAYS = 7
FLOW_SECONDS = 600
LOCAL_OWNER = uuid.UUID("00000000-0000-4000-8000-000000000001")

Exchange = Callable[[dict[str, str]], dict[str, Any]]


class SignInRefused(Exception):
    """Sign-in did not go through. `code` is safe to show; it names the kind of problem only."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _emails(raw: str) -> frozenset[str]:
    return frozenset(e.strip().lower() for e in raw.replace(";", ",").split(",") if e.strip())


@dataclass(frozen=True)
class Settings:
    public_url: str = "http://127.0.0.1:8080"
    client_id: str = ""
    client_secret: str = ""
    admins: frozenset[str] = frozenset()
    allowed: frozenset[str] = frozenset()

    @property
    def google(self) -> bool:
        return bool(self.client_id)

    @property
    def secure(self) -> bool:
        return self.public_url.startswith("https://")

    @property
    def redirect_uri(self) -> str:
        return self.public_url + CALLBACK

    @staticmethod
    def from_env() -> "Settings":
        e = os.environ
        return Settings((e.get("CL_PUBLIC_URL") or "http://127.0.0.1:8080").rstrip("/"),
                        e.get("CL_GOOGLE_CLIENT_ID", "").strip(),
                        e.get("CL_GOOGLE_CLIENT_SECRET", "").strip(),
                        _emails(e.get("CL_ADMIN_EMAILS", "")),
                        _emails(e.get("CL_ALLOWED_EMAILS", "")))

    def check(self) -> None:
        """A half-configured sign-in stops start-up instead of failing at the first visitor."""
        host = urllib.parse.urlsplit(self.public_url)
        if host.scheme not in ("http", "https") or not host.hostname:
            raise RuntimeError("CL_PUBLIC_URL must be an http(s) address")
        if host.scheme == "http" and host.hostname not in ("127.0.0.1", "localhost"):
            raise RuntimeError("CL_PUBLIC_URL must use https unless it is this computer")
        if self.google and not (self.client_secret and self.admins):
            raise RuntimeError("Google sign-in needs CL_GOOGLE_CLIENT_SECRET and CL_ADMIN_EMAILS")


@dataclass(frozen=True)
class Viewer:
    """Who is asking. `user_id` is None for a script using the setup key."""
    user_id: uuid.UUID | None
    name: str
    email: str | None
    admin: bool


OPERATOR = Viewer(None, "operator", None, True)


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


# ---------------- Google ----------------

def begin(cfg: Settings) -> tuple[str, str]:
    """(address to send the person to, value for the short-lived sign-in cookie)."""
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    query = urllib.parse.urlencode({
        "client_id": cfg.client_id, "redirect_uri": cfg.redirect_uri, "response_type": "code",
        "scope": "openid email profile", "state": state, "nonce": nonce,
        "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
        "code_challenge_method": "S256", "prompt": "select_account"})
    return f"{AUTH_URL}?{query}", ".".join((state, nonce, verifier))


def exchange(form: dict[str, str]) -> dict[str, Any]:
    """Swap the one-time code for tokens. The address is fixed. In a deployment the API has no
    internet route, and CL_SIGNIN_PROXY names the proxy that lets it reach this address alone; the
    proxy carries an encrypted tunnel and never sees the code or the secret."""
    proxy = os.environ.get("CL_SIGNIN_PROXY", "").strip()
    web = urllib.request.build_opener(
        *([urllib.request.ProxyHandler({"https": proxy})] if proxy else []))
    req = urllib.request.Request(  # noqa: S310 (constant https address)
        TOKEN_URL, data=urllib.parse.urlencode(form).encode(), method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with web.open(req, timeout=10) as r:
            out = json.loads(r.read(100_000))
    except (OSError, ValueError):
        raise SignInRefused("google_unreachable") from None
    if not isinstance(out, dict):
        raise SignInRefused("google_unreachable")
    return out


def _claims(id_token: str) -> dict[str, Any]:
    try:
        body = id_token.split(".")[1]
        out = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (IndexError, ValueError):
        raise SignInRefused("bad_answer") from None
    if not isinstance(out, dict):
        raise SignInRefused("bad_answer")
    return out


def finish(cfg: Settings, cookie: str, state: str, code: str,
           swap: Exchange = exchange) -> dict[str, str]:
    """Check Google's answer and return the person's sub, email and name."""
    parts = cookie.split(".")
    if len(parts) != 3 or not state or not secrets.compare_digest(parts[0], state):
        raise SignInRefused("expired")
    _, nonce, verifier = parts
    answer = swap({"grant_type": "authorization_code", "code": code,
                   "client_id": cfg.client_id, "client_secret": cfg.client_secret,
                   "redirect_uri": cfg.redirect_uri, "code_verifier": verifier})
    c = _claims(str(answer.get("id_token") or ""))
    exp = c.get("exp")
    if (c.get("iss") not in ISSUERS or c.get("aud") != cfg.client_id
            or not isinstance(exp, int | float) or exp < time.time()
            or not secrets.compare_digest(str(c.get("nonce") or ""), nonce) or not c.get("sub")):
        raise SignInRefused("bad_answer")
    email = str(c.get("email") or "").lower()
    if c.get("email_verified") is not True or not email:
        raise SignInRefused("email_not_verified")
    if email not in cfg.admins and email not in cfg.allowed:
        raise SignInRefused("not_invited")
    return {"sub": str(c["sub"]), "email": email,
            "name": (str(c.get("name") or "").strip() or email.split("@")[0])[:80]}


# ---------------- accounts and sessions ----------------

def remember(conn: psycopg.Connection[Any], cfg: Settings, who: dict[str, str]) -> uuid.UUID:
    """The account for a person Google vouched for, made on their first visit."""
    role = "admin" if who["email"] in cfg.admins else "user"
    row = conn.execute("SELECT id, active FROM users WHERE google_sub = %s",
                       (who["sub"],)).fetchone()
    if row is None and role == "admin":
        # The local owner's checks move to the first admin who signs in with Google.
        row = conn.execute("UPDATE users SET google_sub = %s WHERE id = %s AND google_sub IS NULL "
                           "RETURNING id, active", (who["sub"], LOCAL_OWNER)).fetchone()
    if row is None:
        row = conn.execute(
            """INSERT INTO users (id, google_sub, email, name, role) VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (google_sub) DO UPDATE SET last_seen_at = now() RETURNING id, active""",
            (uuid.uuid4(), who["sub"], who["email"], who["name"], role)).fetchone()
    if row is None or not row[1]:
        raise SignInRefused("switched_off")
    conn.execute("UPDATE users SET email = %s, name = %s, role = %s, last_seen_at = now() "
                 "WHERE id = %s", (who["email"], who["name"], role, row[0]))
    return uuid.UUID(str(row[0]))


def local_owner(conn: psycopg.Connection[Any]) -> uuid.UUID:
    conn.execute("INSERT INTO users (id, name, role) VALUES (%s, 'Owner', 'admin') "
                 "ON CONFLICT (id) DO NOTHING", (LOCAL_OWNER,))
    return LOCAL_OWNER


def open_session(conn: psycopg.Connection[Any], user_id: uuid.UUID) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES "
                 "(%s, %s, now() + make_interval(days => %s))",
                 (digest(token), user_id, SESSION_DAYS))
    return token


def close_session(conn: psycopg.Connection[Any], token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token_hash = %s", (digest(token),))


def whose(conn: psycopg.Connection[Any], cfg: Settings, token: str) -> Viewer | None:
    """The signed-in person, or None. Roles and invitations are read again on every request, so
    taking an address off the list, or switching an account off, works at once."""
    row = conn.execute(
        """SELECT u.id, u.name, u.email, u.role, u.google_sub FROM sessions s
           JOIN users u ON u.id = s.user_id
           WHERE s.token_hash = %s AND s.expires_at > now() AND u.active""",
        (digest(token),)).fetchone()
    if row is None:
        return None
    uid, name, email, role, sub = row
    if cfg.google:
        if sub is None or (email not in cfg.admins and email not in cfg.allowed):
            return None
        return Viewer(uuid.UUID(str(uid)), name, email, email in cfg.admins)
    return Viewer(uuid.UUID(str(uid)), name, email, role == "admin")
