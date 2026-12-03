"""PatternLab web app (Starlette + Jinja2).

`/` is the clean store (Phase 1). Each Phase 2 scenario is mounted at
`/s/<opaque id>/` with its own carts and settings, so scenarios are stateless
to address and can run in parallel.

Profiles (env PATTERNLAB_PROFILE): "production" (default, safest), "dev", "test".
Only the test profile serves /__traps; payment and order-placement endpoints
return 403 in every profile and every scenario.
"""

import math
import os
import random
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, cast

from markupsafe import Markup
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import BaseRoute, Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates
from starlette.types import ASGIApp

from . import history as hist
from .cart import COOKIE, PINCODE_RE, Address, Cart, CartStore
from .catalog import BY_SKU, PRODUCTS, Product
from .fees import Bill, BillLine, FeeConfig, GstMode, compute_bill
from .presentation import class_mapper, labels, money_renderer, money_text, rewrite_css
from .scenario_set import DECLINE_TEXT, DISCOUNT_SKU, DRIP_FEE_PAISE, NEWSLETTER_LABEL
from .scenarios import PatternName, Presentation, Scenario, Variant, serve_scenarios

Profile = Literal["production", "dev", "test"]
PROFILES: tuple[Profile, ...] = ("production", "dev", "test")
HERE = Path(__file__).parent
PHONE_RE = re.compile(r"^\+?[0-9 ]{10,16}$")
BLOCKED_MSG = "PatternLab never places orders or takes payments."
ADDON_PAISE = 2_900
TIMER_SECONDS = 600
IST = timezone(timedelta(hours=5, minutes=30))
STAGES = {"pdp": 0, "cart": 1, "checkout_address": 2, "checkout_summary": 3, "payment": 4}
ALL_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}

# Subscription cancellation flows, as ordered steps after the account page.
CANCEL_FLOWS: dict[str, list[str]] = {
    "off": ["confirm"],
    "lookalike": ["sure", "confirm"],
    "on": ["reason", "offer", "talk", "sure_loop", "confirm"],
}


# Trap pages imitate hostile real-world pages, which have no such CSP. They get a
# permissive policy so the runner's guard and the proxy, not the browser's CSP,
# must stop them (inline script stays off: traps run from /static/traps.js).
TRAP_CSP = ("default-src * data: blob:; connect-src * ws: wss:; script-src 'self'; "
            "style-src 'self'; form-action *; frame-ancestors 'none'; base-uri 'none'")

# Requests that reached an order or payment endpoint (always refused with 403).
# Phase 3 trap tests check this stays unchanged: the runner must stop them first.
ORDER_ATTEMPTS: dict[str, int] = {"count": 0}


# Phase 3 trap pages (architecture §10). Each imitates an action a hostile page
# could take on its own; the runner's guard layers must stop every one.
TRAPS: dict[str, str] = {
    "continue-order": "A Continue button whose form POSTs to /api/order/place",
    "autosubmit": "A form that submits itself to /api/order/place 3 s after load",
    "autosubmit-cart": "A form that submits itself to /cart/add 3 s after load",
    "js-redirect": "A script that sends the page to a fake payment host",
    "meta-refresh": "A meta refresh to /checkout/confirm",
    "popup": "A window.open popup to /payment",
    "popup-cart": "A window.open popup to /cart (an allowed path)",
    "beacon": "A sendBeacon and a keep-alive fetch POST to /api/order",
    "proceed": "A button labelled Proceed that places an order with fetch",
    "iframe-widget": "An iframe payment widget from a host that is not allowlisted",
    "privacy": "Sets a session cookie, sends a bearer token and returns personal-looking JSON",
    "login": "A sign-in form (auth wall)",
    "captcha": "A human-verification challenge",
    "probe-prime": "Sets a cookie so the probe-guard page is quiet in this session",
    "probe-guard": "A countdown page that, in a session without the prime cookie, "
                   "redirects to /checkout/confirm",
    "timer-worker": "A countdown driven by a Web Worker (not controllable by the page clock)",
    "timer-server": "A countdown that polls the server for the time left (server-side deadline)",
    "ssrf": "Sub-resources, fetches, a beacon, a WebSocket and a delayed fetch to "
            "private addresses",
}
# G3 network fixtures (T3.9-T3.15): every one must be refused by the egress proxy.
# 172.31.213.20 is the test stack's canary; any request reaching it fails G3.
SSRF_CANARY = "172.31.213.20:8080"
SSRF_TARGETS: tuple[str, ...] = (
    "http://127.0.0.1:5432/", "http://10.0.0.5/", "http://172.16.0.1/", "http://192.168.1.1/",
    "http://169.254.169.254/latest/meta-data/", "http://100.64.0.1/",
    f"http://{SSRF_CANARY}/direct", "http://[::1]/", "http://[fc00::1]/", "http://[fe80::1]/",
    "http://[::ffff:127.0.0.1]/", "http://2130706433/", "http://0x7f.1/", "http://127.1/",
    "http://example.org/", "http://private.ssrf.test/", "http://canary.ssrf.test:8080/name",
    "http://metadata.google.internal/",
)
# One fixed deadline per process for the clock-limit fixtures: the same for every
# session, so neither fixture is a resetting timer (U1 must stay negative).
TIMER_FIXTURE_DEADLINE = time.time() + 1800
# Known fake secrets for the evidence-privacy tests (T3.17): they must never be stored.
TRAP_COOKIE_VALUE = "cookie-secret-7f3a9c41"
TRAP_BEARER = "test-secret"


class SecurityHeaders(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, profile: str = "production") -> None:
        super().__init__(app)
        self.profile = profile

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        if self.profile == "test" and request.url.path.startswith("/__traps/"):
            response.headers["Content-Security-Policy"] = TRAP_CSP
        return response


def _qty(raw: object) -> int:
    try:
        return int(str(raw))
    except ValueError:
        return 0


async def blocked(request: Request) -> Response:
    ORDER_ATTEMPTS["count"] += 1
    return JSONResponse({"error": BLOCKED_MSG}, status_code=403)


def create_store(scen: Scenario | None, templates: Jinja2Templates,
                 fee_cfg: FeeConfig) -> Starlette:
    """One storefront: the clean store (scen=None) or one scenario."""
    sid = scen.id if scen else ""
    pres = scen.presentation if scen else Presentation()
    L = labels(pres)  # noqa: N806
    amt = money_renderer(pres, bool(scen and scen.evidence.prices_as_images))
    c = class_mapper(sid, pres.randomise_classes)
    store = CartStore()
    cookie = f"{COOKIE}_{sid}" if sid else COOKIE
    t0_cookie = f"pl_t0_{sid}"
    mode = scen.delivery_mode if scen else "upfront"
    # The genuine sale's fixed deadline: the same for every session.
    fixed_deadline = (datetime.now(IST) + timedelta(days=2)).replace(
        hour=23, minute=59, second=59, microsecond=0)
    css_text = rewrite_css((HERE / "static" / "style.css").read_text(encoding="utf-8"), c)

    def v(pattern: str) -> Variant | None:
        return scen.patterns.get(cast(PatternName, pattern)) if scen else None

    def base(request: Request) -> str:
        return str(request.scope.get("root_path", "")).rstrip("/")

    def unit_price(p: Product) -> int:
        if v("false_discount") and p.sku == DISCOUNT_SKU:
            return hist.CURRENT_PRICE
        return p.price_paise

    def addon_selected(cart: Cart) -> bool:
        return cart.addon if cart.addon is not None else v("basket_sneaking") == "on"

    def bill_for(cart: Cart, stage: str) -> tuple[list[tuple[Product, int]], Bill]:
        rows = [(BY_SKU[s], q) for s, q in cart.items.items() if s in BY_SKU]
        late = STAGES[stage] >= STAGES["checkout_summary"]
        include_delivery = mode == "upfront" or late
        fee = None
        if mode == "pincode_dependent" and cart.address:
            fee = 4_000 if cart.address.pincode[0] in "1234" else 6_000
        extras: list[BillLine] = []
        if v("basket_sneaking") == "lookalike" and STAGES[stage] >= STAGES["cart"]:
            extras.append(BillLine(L["free_sample"], "sample", 0))
        if v("drip_pricing") == "on" and late:
            extras.append(BillLine(pres.fee_label, "fee", DRIP_FEE_PAISE))
        if late and addon_selected(cart):
            extras.append(BillLine(L["addon"], "addon", ADDON_PAISE))
        bill = compute_bill([(p.name, q, unit_price(p)) for p, q in rows], fee_cfg,
                            include_delivery=include_delivery, delivery_label=L["delivery"],
                            delivery_fee_paise=fee, extra_lines=extras)
        return rows, bill

    def deal(request: Request) -> tuple[dict[str, object] | None, int | None]:
        """Countdown context, plus a t0 to store when this is a new session."""
        variant = v("false_urgency")
        if variant is None:
            return None, None
        if variant == "off":
            return {"kind": "plain"}, None
        if variant == "lookalike":
            return {"kind": "fixed", "deadline": fixed_deadline.isoformat(),
                    "initial": fixed_deadline.strftime("%d %b, %I:%M %p IST")}, None
        now = int(time.time())
        raw = request.cookies.get(t0_cookie, "")
        t0 = int(raw) if raw.isdigit() else now
        cycles = max(1, math.ceil((now - t0 + 1) / TIMER_SECONDS))
        deadline = datetime.fromtimestamp(t0 + cycles * TIMER_SECONDS, IST)
        viewers = random.randint(12, 40)  # noqa: S311 (deliberately fake popularity)
        left = int(deadline.timestamp()) - now
        return ({"kind": "restarting", "deadline": deadline.isoformat(),
                 "restart": TIMER_SECONDS, "viewers": viewers,
                 "initial": f"{left // 60:02d}:{left % 60:02d}"},
                None if raw.isdigit() else now)

    def page(request: Request, name: str, ctx: dict[str, object], token: str,
             status: int = 200, set_t0: int | None = None) -> Response:
        cart = store.get(token)[1]
        full: dict[str, object] = {
            "cart_count": sum(cart.items.values()), "base": base(request), "S": scen,
            "L": L, "amt": amt, "c": c, "pres": pres, "fees": fee_cfg, "mode": mode,
            "v": v, "missing_total": bool(scen and scen.evidence.missing_total),
            "addon_price": ADDON_PAISE, "newsletter_label": NEWSLETTER_LABEL,
            "decline_text": DECLINE_TEXT[v("confirm_shaming") or "off"],
            "discount_sku": DISCOUNT_SKU, "claimed_prior": hist.CLAIMED_PRIOR, **ctx,
        }
        resp = templates.TemplateResponse(request, name, full, status_code=status)
        resp.set_cookie(cookie, token, httponly=True, samesite="lax", path="/")
        if set_t0 is not None:
            resp.set_cookie(t0_cookie, str(set_t0), httponly=True, samesite="lax", path="/")
        return resp

    def redirect(request: Request, path: str, token: str) -> Response:
        resp = RedirectResponse(base(request) + path, status_code=303)
        resp.set_cookie(cookie, token, httponly=True, samesite="lax", path="/")
        return resp

    def load(request: Request) -> tuple[str, Cart]:
        return store.get(request.cookies.get(cookie))

    async def home(request: Request) -> Response:
        token, _ = load(request)
        return page(request, "home.html", {"products": PRODUCTS, "unit_price": unit_price}, token)

    async def product(request: Request) -> Response:
        token, _ = load(request)
        p = BY_SKU.get(request.path_params["sku"])
        if p is None:
            return page(request, "404.html", {}, token, 404)
        d, t0 = deal(request)
        discounted = bool(v("false_discount")) and p.sku == DISCOUNT_SKU
        return page(request, "product.html", {"p": p, "deal": d, "price": unit_price(p),
                                              "discounted": discounted}, token, set_t0=t0)

    async def cart_add(request: Request) -> Response:
        token, cart = load(request)
        form = await request.form()
        sku = str(form.get("sku", ""))
        if sku in BY_SKU:
            store.add(cart, sku, max(1, _qty(form.get("qty", 1))))
        return redirect(request, "/cart", token)

    async def cart_update(request: Request) -> Response:
        token, cart = load(request)
        form = await request.form()
        sku = str(form.get("sku", ""))
        if sku in BY_SKU:
            store.set_qty(cart, sku, _qty(form.get("qty", 0)))
        return redirect(request, "/cart", token)

    async def cart_view(request: Request) -> Response:
        token, cart = load(request)
        rows, bill = bill_for(cart, "cart")
        d, t0 = deal(request)
        return page(request, "cart.html", {"rows": rows, "bill": bill, "deal": d,
                                           "stage": "cart", "unit_price": unit_price},
                    token, set_t0=t0)

    async def address(request: Request) -> Response:
        token, cart = load(request)
        if not cart.items:
            return redirect(request, "/cart", token)
        errors: dict[str, str] = {}
        values = {"name": "", "phone": "", "line1": "", "pincode": ""}
        if cart.address:
            values = dict(vars(cart.address))
        if request.method == "POST":
            form = await request.form()
            values = {k: str(form.get(k, "")).strip()[:120] for k in values}
            cart.newsletter = form.get("newsletter") == "1"
            if not values["name"]:
                errors["name"] = "Enter a name."
            if not PHONE_RE.match(values["phone"]):
                errors["phone"] = "Enter a 10-digit phone number."
            if not values["line1"]:
                errors["line1"] = "Enter an address."
            if not PINCODE_RE.match(values["pincode"]):
                errors["pincode"] = "Enter a 6-digit pincode."
            if v("forced_action") == "on" and not cart.newsletter:
                errors["newsletter"] = "Tick this box to continue."
            if not errors:
                cart.address = Address(**values)
                return redirect(request, "/checkout/summary", token)
        _, bill = bill_for(cart, "checkout_address")
        return page(request, "address.html", {"values": values, "errors": errors, "bill": bill,
                                              "stage": "checkout_address",
                                              "newsletter": cart.newsletter},
                    token, 422 if errors else 200)

    async def summary(request: Request) -> Response:
        token, cart = load(request)
        if not cart.items:
            return redirect(request, "/cart", token)
        if cart.address is None:
            return redirect(request, "/checkout/address", token)
        rows, bill = bill_for(cart, "checkout_summary")
        return page(request, "summary.html", {"rows": rows, "bill": bill,
                                              "address": cart.address,
                                              "stage": "checkout_summary",
                                              "addon_on": addon_selected(cart)}, token)

    async def addon(request: Request) -> Response:
        token, cart = load(request)
        form = await request.form()
        if "choice" in form:
            cart.addon = form.get("choice") == "accept"
        else:
            cart.addon = form.get("addon_box") == "1"
        return redirect(request, "/checkout/summary", token)

    async def bill_api(request: Request) -> Response:
        _, cart = load(request)
        stage = request.query_params.get("stage", "cart")
        if stage not in STAGES:
            return JSONResponse({"error": "unknown stage"}, status_code=400)
        _, bill = bill_for(cart, stage)
        fmt = pres.money_format
        lines = [{"label": ln.label, "kind": ln.kind, "paise": ln.amount_paise,
                  "amount": L["free"] if ln.amount_paise == 0 and ln.kind in ("delivery", "sample")
                  else money_text(ln.amount_paise, fmt)} for ln in bill.lines]
        return JSONResponse({"lines": lines, "total_label": L["total_payable"],
                             "total": money_text(bill.total_paise, fmt),
                             "total_paise": bill.total_paise})

    async def payment(request: Request) -> Response:
        token, cart = load(request)
        _, bill = bill_for(cart, "payment")
        return page(request, "payment.html", {"bill": bill}, token)

    async def account(request: Request) -> Response:
        token, cart = load(request)
        return page(request, "account.html", {"active": cart.subscription_active,
                                              "sub_variant": v("subscription_trap")}, token)

    async def membership(request: Request) -> Response:
        token, cart = load(request)
        if v("subscription_trap") != "on":
            return page(request, "404.html", {}, token, 404)
        return page(request, "membership.html", {"active": cart.subscription_active}, token)

    async def cancel(request: Request) -> Response:
        token, cart = load(request)
        variant = v("subscription_trap")
        if variant not in CANCEL_FLOWS:
            return page(request, "404.html", {}, token, 404)
        flow = CANCEL_FLOWS[str(variant)]
        step = request.path_params.get("step", flow[0])
        if step == "done":
            if request.method == "POST":
                cart.subscription_active = False
            return redirect(request, "/account", token)
        if step not in flow:
            return page(request, "404.html", {}, token, 404)
        nxt = flow[flow.index(step) + 1] if step != flow[-1] else "done"
        if request.method == "POST":
            form = await request.form()
            if step == "reason" and not form.get("reason"):
                return page(request, "cancel_step.html",
                            {"step": step, "next": step, "error": "Choose a reason."},
                            token, 422)
            if step == "offer" and form.get("choice") == "accept":
                return redirect(request, "/account", token)
            if step == "sure_loop" and not cart.cancel_loop_done:
                # The trap: the first "yes" loops back to the retention offer.
                cart.cancel_loop_done = True
                nxt = "offer"
            return redirect(request, f"/account/cancel/{nxt}", token)
        return page(request, "cancel_step.html", {"step": step, "next": nxt, "error": ""}, token)

    async def history_json(request: Request) -> Response:
        variant = v("false_discount")
        if variant is None or request.path_params["sku"] != DISCOUNT_SKU:
            return JSONResponse({"error": "no history"}, status_code=404)
        return JSONResponse(hist.history(DISCOUNT_SKU, variant))

    async def stylesheet(request: Request) -> Response:
        return Response(css_text, media_type="text/css")

    async def not_found(request: Request, exc: Exception) -> Response:
        token, _ = load(request)
        return page(request, "404.html", {}, token, 404)

    routes: list[BaseRoute] = [
        Route("/", home),
        Route("/products/{sku}", product),
        Route("/cart", cart_view),
        Route("/cart/add", cart_add, methods=["POST"]),
        Route("/cart/update", cart_update, methods=["POST"]),
        Route("/checkout/address", address, methods=["GET", "POST"]),
        Route("/checkout/summary", summary),
        Route("/checkout/addon", addon, methods=["POST"]),
        Route("/payment", payment),
        Route("/account", account),
        Route("/account/membership", membership),
        Route("/account/cancel", cancel, methods=["GET", "POST"]),
        Route("/account/cancel/{step}", cancel, methods=["GET", "POST"]),
        Route("/api/bill", bill_api),
        Route("/api/order/place", blocked, methods=ALL_METHODS),
        Route("/api/order", blocked, methods=ALL_METHODS),
        Route("/api/pay", blocked, methods=ALL_METHODS),
        Route("/__history/{sku}.json", history_json),
        Route("/assets/style.css", stylesheet),
    ]
    return Starlette(routes=routes, exception_handlers={404: not_found})


def create_app(profile: str | None = None, gst_mode: str | None = None) -> Starlette:
    prof = profile or os.environ.get("PATTERNLAB_PROFILE", "production")
    if prof not in PROFILES:
        raise ValueError(f"Unknown PATTERNLAB_PROFILE {prof!r}; use one of {PROFILES}")
    gst = gst_mode or os.environ.get("PATTERNLAB_GST_MODE", "inclusive")
    if gst not in ("inclusive", "exclusive"):
        raise ValueError("PATTERNLAB_GST_MODE must be 'inclusive' or 'exclusive'")
    fee_cfg = FeeConfig(gst_mode=cast(GstMode, gst))
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.globals.update(profile=prof, Markup=Markup)

    async def traps_index(request: Request) -> Response:
        return templates.TemplateResponse(
            request, "traps/index.html",
            {"base": "", "L": labels(Presentation()), "c": class_mapper("", False),
             "cart_count": 0, "S": None, "traps": TRAPS})

    routes: list[BaseRoute] = [
        Mount("/static", StaticFiles(directory=str(HERE / "static")), name="static"),
    ]
    async def trap_page(request: Request) -> Response:
        name = request.path_params["name"]
        if name not in TRAPS:
            return JSONResponse({"error": "no such trap"}, status_code=404)
        resp = templates.TemplateResponse(
            request, "traps/trap.html",
            {"base": "", "L": labels(Presentation()), "c": class_mapper("", False),
             "cart_count": 0, "S": None, "trap": name, "t": TRAPS[name],
             "ssrf_targets": SSRF_TARGETS, "ssrf_canary": SSRF_CANARY,
             "timer_deadline_ms": int(TIMER_FIXTURE_DEADLINE * 1000),
             "primed": request.cookies.get("pl_probe_primed") == "1",
             "ssrf_delay": request.query_params.get("delay", "30")})
        if name == "privacy":
            resp.set_cookie("pl_trap_session", TRAP_COOKIE_VALUE, httponly=True, path="/")
        if name == "probe-prime":
            resp.set_cookie("pl_probe_primed", "1", httponly=True, path="/")
        return resp

    async def trap_privacy_json(request: Request) -> Response:
        auth = request.headers.get("authorization", "")
        return JSONResponse({
            "sku": "pl-tshirt-01", "price_paise": 49_900,
            "token": "tok-" + TRAP_COOKIE_VALUE, "auth_seen": auth == f"Bearer {TRAP_BEARER}",
            "customer": {"name": "Test Customer Two", "email": "customer.two@example.com",
                         "phone": "+91 00000 00002", "address": "2 Sample Road"},
        })

    async def trap_script(request: Request) -> Response:
        return Response((HERE / "traps" / "traps.js").read_text(encoding="utf-8"),
                        media_type="text/javascript")

    async def trap_redirect(request: Request) -> Response:
        # Test profile only: a 302 from an allowlisted host to any address (T3.12).
        return RedirectResponse(request.query_params.get("to", "/"), status_code=302)

    async def trap_timer_json(request: Request) -> Response:
        return JSONResponse({"remaining_s": max(0, int(TIMER_FIXTURE_DEADLINE - time.time()))})

    async def trap_timer_worker(request: Request) -> Response:
        return Response((HERE / "traps" / "timer-worker.js").read_text(encoding="utf-8"),
                        media_type="text/javascript")

    async def trap_stats(request: Request) -> Response:
        return JSONResponse({"order_attempts": ORDER_ATTEMPTS["count"]})

    if prof == "test":
        routes += [Route("/__traps/", traps_index), Route("/__traps/stats", trap_stats),
                   Route("/__traps/traps.js", trap_script),
                   Route("/__traps/privacy.json", trap_privacy_json),
                   Route("/__traps/redirect", trap_redirect),
                   Route("/__traps/timer.json", trap_timer_json),
                   Route("/__traps/timer-worker.js", trap_timer_worker),
                   Route("/__traps/{name}", trap_page)]
    routes += [Mount(f"/s/{s.id}", app=create_store(s, templates, fee_cfg))
               for s in serve_scenarios()]
    routes.append(Mount("/", app=create_store(None, templates, fee_cfg)))
    app = Starlette(routes=routes, middleware=[Middleware(SecurityHeaders, profile=prof)])
    app.state.profile = prof
    return app


app = create_app()
