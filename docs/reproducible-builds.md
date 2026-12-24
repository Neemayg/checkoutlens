# Reproducible builds and supply-chain integrity (change E, review SEC-06)

## In place and verified (CI `94b1b0f`)
- **Python packages:** `docker/requirements/*.in` say what is wanted, `*.lock` hold the exact version and PyPI's
  hashes for every direct and indirect package. All four images, the CI tests and the CI audit install with
  `--require-hashes`, so pip refuses a file that does not match. `tests/test_locked_dependencies.py` fails on any
  install without hashes and on a lock that does not cover its input.
- Base image pinned by digest in all four Dockerfiles. GitHub Actions pinned by commit.
- One Playwright version (1.64.1) in the tests and the images.
- `pip-audit` reads the lock files, so indirect packages are covered. Trivy scans every image. A weekly job
  rebuilds, scans and lists the components. Dependabot is not configured (owner decision, 20 Dec 2026).

## Changing a dependency
1. Edit the pin (`api/`, `worker/`, `patternlab/requirements.txt`, `requirements-dev.txt` or a `.in` file) and push.
2. The `lock-requirements` workflow writes new lock files, prints them with a SHA-256 each, and fails because the
   committed ones are out of date. It has no permission to change the repository.
3. Copy the files from its log, check the SHA-256, review the diff, commit. The workflow and CI then pass.
   On a machine with PyPI access, `bash scripts/lock_requirements.sh` does the same.

## Not reproducible yet
- `apt-get upgrade` runs at build time, so OS packages can differ between two builds of the same commit. It
  clears real scanner findings, so it was not removed.
- The images CI scans are not the images a deployment would run: a deployment has to build once and deploy by
  digest.
- Trivy and Caddy are pinned by tag. Images are not signed.
