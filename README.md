# CheckoutLens

CheckoutLens walks a scripted online checkout up to the order summary and records what the shopper sees at each step: prices, fees, cart items, pre-ticked boxes and timers. It then produces **evidence-backed observations** of possible dark-pattern signals (drip pricing, basket sneaking, timer behaviour, …) for a human to review.

> Technical observations and evidence only. Not legal advice. Not an audit certificate or a determination of regulatory compliance. Findings are signals requiring human review.

**Status: Phase 1 (PatternLab clean store).** No CheckoutLens runner or detectors exist yet; third-party targets are disabled. See `docs/scope-and-ethics.md` for what this project will and won't do.

## Layout
| Path | Phase 0 contents |
|---|---|
| `worker/checkoutlens_core/` | Wording guard, fixed disclaimer, synthetic test data loader |
| `db/migrations/` | `0001`: `targets`, `jobs` (lease columns), `guard_events` |
| `docker-compose.yml` | Postgres; internal-only runner network; egress-proxy placeholder |
| `scripts/` | Repo hygiene scanner; Docker acceptance tests |
| `patternlab/` | Fictional demo store (clean, Phase 1), see its README |
| `dashboard/`, `api/`, `proxy/` | Placeholders for later phases |

## Run the Phase 0 checks
```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python scripts/check_repo_hygiene.py && ruff check . && mypy && pytest
cp .env.example .env            # set your own local password
bash scripts/g0_docker_tests.sh # needs Docker running
```
