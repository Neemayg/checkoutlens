# PatternLab

CheckoutLens's own **fictional** demo store and ground-truth test target. Phase 1 is the **clean** store: every fee is disclosed on the product page and in the cart, nothing is pre-ticked, there are no timers, and **payment is fully simulated**. `/api/pay` and `/api/order/place` return 403 in every profile.

Stack: Python, Starlette + Jinja2, served by uvicorn. No JavaScript and no third-party scripts. (Changed from Next.js on 3 Dec 2026 with the owner's approval, because npm packages could not be installed in the build environment. The dashboard stays Next.js.)

## Run
```bash
pip install -r patternlab/requirements.txt
cd patternlab && PATTERNLAB_PROFILE=dev uvicorn patternlab.app:app --port 3000
# open http://127.0.0.1:3000
```

| Env var | Values | Default |
|---|---|---|
| `PATTERNLAB_PROFILE` | `production`, `dev`, `test` (only `test` serves `/__traps/`) | `production` |
| `PATTERNLAB_GST_MODE` | `inclusive`, `exclusive` (both disclosed upfront) | `inclusive` |

## Pages
`/` shop (12 products) · `/products/{sku}` · `/cart` · `/checkout/address` (pincode) · `/checkout/summary` · `/payment` (simulated) · `/account` (dummy subscription) · `/__traps/` (test profile only; empty until Phase 3)

## Fee rules (clean store)
Delivery ₹40, free on orders of ₹499 or more. GST is either included in prices or added as a disclosed 18% line. There are no other fees.
