# CheckoutLens

CheckoutLens drives a browser through a scripted online checkout, stopping at the order summary, and records what the shopper sees at each step: prices, fees, cart items, pre-ticked boxes, timers and wording. It then raises **evidence-backed observations** of possible dark-pattern signals for a person to review. Every observation carries the page, stage and text it came from, plus an image crop when exactly one visible element matches it.

> Technical observations and evidence only. Not legal advice. Not an audit certificate or a determination of regulatory compliance. A finding says "pattern observed — needs review". It never says that a company broke the law.

**Status:** works on PatternLab, the bundled set of demo shops. Checking a real order is planned, not built (`docs/real-orders-rules.md`). Third-party sites are **disabled**, and nothing is deployed. See `docs/scope-and-ethics.md` for what this project will and will not do.

## What you see
1. **Check a shop.** Pick a demo shop and press one button. You can follow the check page by page while it runs.
2. **The result.** One sentence, such as "₹49 of your ₹288 bill was added along the way", then the bill with the late charge marked, where each line first appeared, and whether it adds up.
3. **The proof.** A picture of every page, with the charge marked on it. Names and addresses are blacked out.
4. **How accurate is it?** The recorded test results in plain words, including what has not been measured.

![A result: ₹49 of a ₹288 bill was added along the way, with the late handling fee marked](docs/images/result.png)

The shop in the picture is fictional. A technical record sits behind each result, for reviewers.

## What it checks

| Pattern | What is looked at |
|---|---|
| Drip pricing | Fees that appear late or only at the last step |
| Basket sneaking | Items or add-ons that reach the cart without a user action (pre-ticked boxes, auto-added plans) |
| Timer behaviour | Countdown timers that reset when the page is opened fresh |
| Confirm shaming | Decline wording that is emotionally loaded compared with the accept wording |
| False discount | A struck-through price that the price history does not support |
| Forced action | Extra sign-ups or consents that are required to complete the purchase |
| Subscription trap | A cancellation path that is longer or harder to reach than the sign-up |

A pattern that cannot be judged from the evidence is reported as **not evaluated**, with the reason, instead of being guessed.

## How it works

```
dashboard / API  ->  job queue (Postgres)  ->  worker  ->  browser runner
                                                              |  (only path out)
                                                         egress proxy  ->  PatternLab
worker -> extractors -> timeline -> detectors -> evidence crops -> report  ->  API / dashboard
```

- The browser has **no network route** except an egress proxy (Smokescreen) with an allow-list. A guard blocks order, payment and sign-in requests, pop-ups and unexpected navigation, and records each block.
- The API takes IDs only (never a URL) and serves a report only if it passes its own checks: the fixed disclaimer, no banned wording, and evidence on every observed finding.
- Reviews record a person's judgement and never change a finding.

## Layout
| Path | Contents |
|---|---|
| `worker/` | Runner and guard, extractors, detectors, evidence, the worker loop |
| `api/` | FastAPI service and the no-build dashboard (served at `/ui`) |
| `patternlab/` | Fictional demo store with switchable dark patterns and ground-truth manifests |
| `eval/` | Evaluation harness and recorded results |
| `db/migrations/` | Schema, numbered up/down pairs |
| `proxy/` | Egress proxy profiles (`prod`, `dev`, `test`) |
| `docker/`, `docker-compose*.yml` | Images and stacks (base, G3 network tests, full local stack) |
| `docs/` | Phase reports, scope and ethics, regulatory notes |
| `scripts/` | Hygiene scan, held-out isolation check, Docker acceptance and smoke tests |

## Run it locally

Checks and tests:
```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m playwright install chromium
python scripts/check_repo_hygiene.py && python scripts/check_heldout_isolation.py
ruff check . && mypy && pytest
```

The whole stack with the demo store (needs Docker with Compose and about 6 GB of memory for Docker; local only):
```bash
bash scripts/demo.sh          # start, run six example audits, print the address
bash scripts/demo.sh token    # the sign-in token
bash scripts/demo.sh check    # if it stalls: memory, container states, recent errors
bash scripts/demo.sh stop     # stop; audits are kept
```
The first start writes `.env` with random passwords (git ignores it). CI runs the same command.
`bash scripts/stack_smoke.sh` is the full test: throwaway secrets, isolation, crash and backup checks.

## Accuracy: what is and is not known

There is **no single accuracy number**, on purpose. Results are reported per pattern and per split in `eval/results/` and on the dashboard's Evaluation page.

- On the **development** scenarios (the ones the detectors were built against) the detectors make no mistakes. That is a regression check, not evidence of real-world accuracy.
- **Held-out batch A** (7 scenarios, locked before detectors were written) was run once with detector 1.0.0 and once with 2.0.0, and has not been run with 2.1.0 or the current 2.2.0. It contains positives for drip pricing and basket sneaking only, so recall for the other five patterns is **not measured** there.
- **Held-out batch B** (12 scenarios) was written *after* the v2 detectors existed, and PatternLab renders decline wording from a fixed text. It tests layout and rendering variation, not new wording, so it is weaker evidence.
- **Independent wording:** on real shop texts labelled by university researchers, in a half nobody here had read, detector 2.2.0 finds 50 of 67 shaming texts and 51 of 70 countdowns, with no false alarms in 1,171 other texts. Before it was widened it found 29 and 18. The other five patterns have no independent test (`eval/external/README.md`).
- **Real-world accuracy has not been measured.** No third-party site has been audited.

## Limitations
- The demo store, its ground truth and the detectors were all written by the same author, so every score here is optimistic.
- Real platforms put checkout behind a login and OTP, which an automated, non-signing-in tool will not pass. Real-world coverage is therefore limited to pages that are public and permitted.
- The false-discount check needs 30 days of observed prices; on a real site it will usually say "not evaluated".
- Timers driven by the server clock or by web workers may not be controllable; those are reported as not evaluated.
- Frames, canvases and shadow DOM are not read. When the order summary contains one, or no bill can be found there, the bill checks say "not evaluated" instead of finding nothing. Closed shadow roots cannot be detected.
- Wording checks are rule-based (a word list plus an asymmetry test). They can miss new phrasings and can misread unusual ones.
- Subscription-trap checks run on PatternLab only.
- A finding is a prompt for a human to look, not a conclusion. Exceptions in the guidelines (for example fees disclosed at the time of purchase) need a person's judgement.

## Security notes
Do not commit `.env`, cookies, browser data, traces or screenshots; the hygiene scan and the secret scan in CI check for them. Report problems as described in `SECURITY.md`.

## Licence
MIT. See `LICENSE`.
