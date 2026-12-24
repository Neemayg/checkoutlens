# Phase 0 acceptance report — CLOSED

**Status:** Gate G0 approved by the project owner (3 Dec 2026), based on the MacBook test run below. These results come from the owner's machine log as read and reported by Claude; they have not been executed independently by a third party.

*Run on: project owner's Mac (macOS 27.2.1, Docker Engine 29.5.2, Compose v5.0.2, Python 3.13.6), 2 Dec 2026 18:26–18:31 UTC. Evidence: `g0-run.log` (git-ignored, kept locally). Scope: repository, guardrails, CI. Nothing from Phase 1.*

## Gate G0: **PASSED** (6/6)

| ID | Test | Result | Evidence (g0-run.log) |
|---|---|---|---|
| T0.1 | Hygiene scan, ruff, mypy (strict), pytest | ✅ hygiene 0 problems (32 files) · ruff clean · mypy clean · **19/19 passed** | lines 13–34 |
| T0.2 | Banned-word checker flags `violation`, `non-compliant`, `certified`; clean text passes | ✅ | in the 19 tests |
| T0.3 | Disclaimer equals the v1.1 text exactly | ✅ | in the 19 tests |
| T0.4 | Container on `runner_net` cannot reach the internet | ✅ `PASS T0.4: no direct egress from runner_net (URLError)` | line 3175 |
| T0.5 | Planted secrets, `.env`, trace zip, storage state, cookie files, cookie/auth headers, DB URL with password, real-format phone number and `artefacts/` files all caught; `.gitignore` blocks browser data | ✅ (also verified: a force-added cookie file fails the scan) | in the 19 tests |
| T0.6 | Migration 0001 up → down → up on a clean Postgres; enabling a third-party target is rejected | ✅ `PASS T0.6` | line 3376 |

## Exact commands
All runs used `run-g0.sh` from the repo root (`bash ~/Developer/checkoutlens/run-g0.sh`), which executes in order:

| Step | Command | Log lines |
|---|---|---|
| Environment | `docker version`, `docker compose version`, `python3 --version`, `git --version` | 1–9 |
| Dependencies | `python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt` | 10–13 |
| T0.1, T0.5 (repo) | `python scripts/check_repo_hygiene.py` | 14–15 |
| T0.1 | `ruff check .` · `mypy` | 16–19 |
| T0.1–T0.3, T0.5 | `pytest -v` | 20–34 |
| T0.4, T0.6 | `bash scripts/g0_docker_tests.sh` (`docker compose --profile test config --quiet`; `docker compose --profile test run --rm runner-nettest`; migrations applied with `psql -v ON_ERROR_STOP=1 -f /migrations/0001_init.{up,down,up}.sql`; third-party insert attempted) | 35–3378 |
| Exposure | `docker compose port db 5432` | after 3378 |
| Ignore check | `git check-ignore -v .env` | after exposure check |
| Pinning inputs | `docker images --digests`; `git ls-remote https://github.com/<action> refs/tags/<tag> refs/tags/<tag>^{}` | end of log |

Log file: `~/Developer/checkoutlens/g0-run.log` (2 Dec 2026 18:26–18:31 UTC; git-ignored; kept locally as evidence).

## Additional checks requested in review
| Check | Result |
|---|---|
| Postgres not exposed through a host port | ✅ `docker compose port db 5432` returns no binding (`:0`); no `ports:` in compose; `app_net` is internal |
| Database password never printed | ✅ 0 occurrences of `PASSWORD=` in the log |
| `.env` and local artefacts git-ignored | ✅ `.env`, `.venv/`, caches, `__pycache__/` and `g0-run.log` are all ignored |
| Re-scan after the Docker run (secrets, personal data, traces, restricted files) | ✅ 32 candidate files, 0 problems |
| **Proxy-bypass protection** | ⚠️ **UNTESTED, deferred to Phase 3.** T0.4 proves only that the runner has no *direct* internet route. The proxy is a placeholder that forwards nothing, so bypass resistance (DNS rebinding, private/IPv6/metadata addresses, redirects, sub-resources) is covered by T3.9–T3.16. **CheckoutLens must not be described as able to audit external websites, and third-party targets stay disabled, until those tests pass.** |

## Dependency pinning (from the owner's own pulls and from GitHub, not copied from examples)
| Dependency | Pinned to |
|---|---|
| `actions/checkout` v4 | `11d5960a326750d5838078e36cf38b85af677262` |
| `actions/setup-python` v5 | `a26af69be951a213d495a4c3e4e4022e16d87065` |
| `gitleaks/gitleaks-action` v2 | `ff98106e4c7b2bc287b24eaf42907196329070c7` (commit behind the annotated tag) |
| `postgres:16-alpine` | `sha256:f2f98726820d0342055351c6e9d36e705f5bfffb3dd53ff556325114b08afb6d` |
| `mcr.microsoft.com/playwright/python:v1.64.1-noble` | `sha256:330d401ae23c905896a0c26c66c36fc971b621519e7b11b435a8328d7bf6e031` |
| `busybox:1.36` | **Not pinned (documented exception).** It is the egress-proxy placeholder, is never started in any G0 test, and was never pulled. **Planned replacement:** the maintained SSRF-aware egress proxy selected in Phase 3, pinned to a digest at that point. |

After pinning, the unit tests, ruff, the compose validation and the hygiene scan were re-run: all pass.

## Key decisions
- **Third-party targets are blocked in the schema** (`third_party_disabled_until_g3` CHECK constraint). T0.6 proves an insert with `enabled = true` fails.
- **No published database port**; Phase 0 uses `docker compose exec`.
- **The proxy is an explicit placeholder**; the choice of a maintained SSRF-aware proxy happens in Phase 3.
- **Secret fixtures are generated at runtime**, so the public repo never contains key-shaped strings.
- **Two secret layers:** the project scanner plus gitleaks over the full history in CI.

Verification on 3 Dec 2026: every `uses:` in `ci.yml` references a 40-character commit SHA; every compose image except the busybox placeholder carries an `@sha256:` digest.

## Outstanding items
| Item | Status |
|---|---|
| **Official Gazette PDF** (G.S.R. 789(E), 9 Sep 2026) | **Verified 24 Dec 2026** on egazette.gov.in, see `docs/regulatory/README.md`. Original instruction: record the official source URL, download date and SHA-256 in `docs/regulatory/README.md`. No secondary reproduction is accepted as a substitute |
| Licence | MIT (LICENSE added 3 Dec 2026) |
| First commit / push / publication | **Not done.** Repository is local with no commits and no remote. Requires explicit owner approval |
| Third-party targets | **Disabled** (schema constraint). Stay disabled until G3 passes |
| Phase 1 | **Not started.** Requires explicit owner approval |
