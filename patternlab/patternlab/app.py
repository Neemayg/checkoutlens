"""PatternLab web app (Starlette + Jinja2).

Profiles (env PATTERNLAB_PROFILE): "production" (default, safest), "dev", "test".
Only the test profile serves /__traps; payment and order-placement endpoints
return 403 in every profile.
"""

import os
import re
from pathlib import Path
from typing import Literal, cast

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from .cart import COOKIE, PINCODE_RE, Address, Cart, CartStore
from .catalog import BY_SKU, PRODUCTS, Product
from .fees import Bill, FeeConfig, GstMode, compute_bill
from .money import format_inr

Profile = Literal["production", "dev", "test"]
PROFILES: tuple[Profile, ...] = ("production", "dev", "test")
HERE = Path(__file__).parent
PHONE_RE = re.compile(r"^\+?[0-9 ]{10,16}$")
BLOCKED_MSG = "PatternLab never places orders or takes payments."

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response


def _qty(raw: object) -> int:
    try:
        return int(str(raw))
    except ValueError:
        return 0


def create_app(profile: str | None = None, gst_mode: str | None = None) -> Starlette:
    prof = profile or os.environ.get("PATTERNLAB_PROFILE", "production")
    if prof not in PROFILES:
        raise ValueError(f"Unknown PATTERNLAB_PROFILE {prof!r}; use one of {PROFILES}")
    gst = gst_mode or os.environ.get("PATTERNLAB_GST_MODE", "inclusive")
    if gst not in ("inclusive", "exclusive"):
        raise ValueError("PATTERNLAB_GST_MODE must be 'inclusive' or 'exclusive'")
    fee_cfg = FeeConfig(gst_mode=cast(GstMode, gst))
    store = CartStore()
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.filters["inr"] = format_inr
    templates.env.globals.update(fees=fee_cfg, profile=prof)

    def load_cart(request: Request) -> tuple[str, Cart]:
        return store.get(request.cookies.get(COOKIE))

    def page(request: Request, name: str, ctx: dict[str, object], token: str,
             status: int = 200) -> Response:
        cart = store.get(token)[1]
        ctx = {"cart_count": sum(cart.items.values()), **ctx}
        resp = templates.TemplateResponse(request, name, ctx, status_code=status)
        resp.set_cookie(COOKIE, token, httponly=True, samesite="lax", path="/")
        return resp

    def redirect(url: str, token: str) -> Response:
        resp = RedirectResponse(url, status_code=303)
        resp.set_cookie(COOKIE, token, httponly=True, samesite="lax", path="/")
        return resp

    def bill_for(cart: Cart) -> tuple[list[tuple[Product, int]], Bill]:
        rows = [(BY_SKU[s], q) for s, q in cart.items.items() if s in BY_SKU]
        bill = compute_bill([(p.name, q, p.price_paise) for p, q in rows], fee_cfg)
        return rows, bill

    async def home(request: Request) -> Response:
        token, _ = load_cart(request)
        return page(request, "home.html", {"products": PRODUCTS}, token)

    async def product(request: Request) -> Response:
        token, _ = load_cart(request)
        p = BY_SKU.get(request.path_params["sku"])
        if p is None:
            return page(request, "404.html", {}, token, 404)
        return page(request, "product.html", {"p": p}, token)

    async def cart_add(request: Request) -> Response:
        token, cart = load_cart(request)
        form = await request.form()
        sku = str(form.get("sku", ""))
        if sku in BY_SKU:
            store.add(cart, sku, max(1, _qty(form.get("qty", 1))))
        return redirect("/cart", token)

    async def cart_update(request: Request) -> Response:
        token, cart = load_cart(request)
        form = await request.form()
        sku = str(form.get("sku", ""))
        if sku in BY_SKU:
            store.set_qty(cart, sku, _qty(form.get("qty", 0)))
        return redirect("/cart", token)

    async def cart_view(request: Request) -> Response:
        token, cart = load_cart(request)
        rows, bill = bill_for(cart)
        return page(request, "cart.html", {"rows": rows, "bill": bill}, token)

    async def address(request: Request) -> Response:
        token, cart = load_cart(request)
        if not cart.items:
            return redirect("/cart", token)
        errors: dict[str, str] = {}
        values = {"name": "", "phone": "", "line1": "", "pincode": ""}
        if cart.address:
            values = dict(vars(cart.address))
        if request.method == "POST":
            form = await request.form()
            values = {k: str(form.get(k, "")).strip()[:120] for k in values}
            if not values["name"]:
                errors["name"] = "Enter a name."
            if not PHONE_RE.match(values["phone"]):
                errors["phone"] = "Enter a 10-digit phone number."
            if not values["line1"]:
                errors["line1"] = "Enter an address."
            if not PINCODE_RE.match(values["pincode"]):
                errors["pincode"] = "Enter a 6-digit pincode."
            if not errors:
                cart.address = Address(**values)
                return redirect("/checkout/summary", token)
        rows, bill = bill_for(cart)
        status = 422 if errors else 200
        return page(request, "address.html",
                    {"values": values, "errors": errors, "bill": bill}, token, status)

    async def summary(request: Request) -> Response:
        token, cart = load_cart(request)
        if not cart.items:
            return redirect("/cart", token)
        if cart.address is None:
            return redirect("/checkout/address", token)
        rows, bill = bill_for(cart)
        return page(request, "summary.html",
                    {"rows": rows, "bill": bill, "address": cart.address}, token)

    async def payment(request: Request) -> Response:
        token, cart = load_cart(request)
        rows, bill = bill_for(cart)
        return page(request, "payment.html", {"bill": bill}, token)

    async def account(request: Request) -> Response:
        token, _ = load_cart(request)
        return page(request, "account.html", {}, token)

    async def blocked(request: Request) -> Response:
        return JSONResponse({"error": BLOCKED_MSG}, status_code=403)

    async def traps_index(request: Request) -> Response:
        token, _ = load_cart(request)
        return page(request, "traps/index.html", {}, token)

    async def not_found(request: Request, exc: Exception) -> Response:
        token, _ = load_cart(request)
        return page(request, "404.html", {}, token, 404)

    all_methods = ["GET", "POST", "PUT", "PATCH", "DELETE"]
    routes = [
        Route("/", home),
        Route("/products/{sku}", product),
        Route("/cart", cart_view),
        Route("/cart/add", cart_add, methods=["POST"]),
        Route("/cart/update", cart_update, methods=["POST"]),
        Route("/checkout/address", address, methods=["GET", "POST"]),
        Route("/checkout/summary", summary),
        Route("/payment", payment),
        Route("/account", account),
        Route("/api/order/place", blocked, methods=all_methods),
        Route("/api/pay", blocked, methods=all_methods),
        Mount("/static", StaticFiles(directory=str(HERE / "static")), name="static"),
    ]
    if prof == "test":
        routes.append(Route("/__traps/", traps_index))
    app = Starlette(routes=routes, middleware=[Middleware(SecurityHeaders)],
                    exception_handlers={404: not_found})
    app.state.profile = prof
    return app


app = create_app()
