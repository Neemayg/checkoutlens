# Reproducible builds and supply-chain integrity (change E)

## In place and verified
- Base image: `mcr.microsoft.com/playwright/python:v1.64.1-noble@sha256:...` is pinned by digest in all
  four Dockerfiles. CI builds and scans every image with Trivy (`image-scan`).
- Direct dependencies are pinned to exact versions in `api/`, `worker/`, `patternlab/requirements.txt`
  and `requirements-dev.txt`; `pip-audit` checks each file against the advisory database in CI.
- GitHub Actions are pinned by commit SHA. Trivy is pinned by tag.
- Dependabot is not configured (removed on 20 Dec 2026 by owner decision, to return under an agreed
  policy). `.github/workflows/scheduled-scan.yml` stays (weekly rebuild, vulnerability scan and a CycloneDX bill of
  materials per image; the component counts are printed, the files are not stored yet because a SHA-pinned
  upload-artifact action could not be verified from the workspace).

## Not done: hash-locked transitive dependencies (unresolved)
Hash locking needs the package index. The development workspace has no access to PyPI, so no hash could be
generated or checked here, and this project does not commit hashes it has not verified. Transitive
dependencies are therefore still resolved at image build time, and each image still runs
`apt-get upgrade` and `pip install --upgrade` of a few packages, which are the two remaining sources of
build-to-build drift. Neither was changed blindly: they were added to clear real Trivy findings.

Owner step (once, on a machine with network access):
1. `bash scripts/lock_requirements.sh` writes `api/requirements.lock`, `worker/requirements.lock`,
   `patternlab/requirements.lock` and `requirements-dev.lock`.
2. Run `pip-audit --requirement <file>.lock --no-deps --disable-pip` on each and the full test suite.
3. Commit the lock files and switch the Dockerfiles to `pip install --require-hashes -r <file>.lock`.
4. Re-run CI. Until then nothing in the documentation may describe the build as hash-locked.

Also deferred (deployment gates): Trivy and Caddy by digest, building once and deploying by digest,
image signing, and the Playwright version alignment (images use 1.64.1; `worker/requirements.txt` and
`requirements-dev.txt` pin 1.63.0, so the tests and the container run different driver versions).
