# Runner/worker image. Playwright's Python package is pinned to the image's own
# version (1.64.1), which matches the browsers the image ships.
FROM mcr.microsoft.com/playwright/python:v1.64.1-noble@sha256:330d401ae23c905896a0c26c66c36fc971b621519e7b11b435a8328d7bf6e031
# Security updates for the base image's OS packages and its bundled Python tooling (see
# scripts/trivy_summary.py; a newer pinned base is the cleaner fix and a deployment-time task).
RUN apt-get update && apt-get -y upgrade && rm -rf /var/lib/apt/lists/*
# Exact versions with PyPI's hashes (review SEC-06). Made by .github/workflows/lock.yml.
COPY docker/requirements/system.lock docker/requirements/worker.lock /tmp/req/
RUN pip install --no-cache-dir --break-system-packages --require-hashes --upgrade -r /tmp/req/system.lock \
 && pip install --no-cache-dir --break-system-packages --require-hashes -r /tmp/req/worker.lock \
 && rm -rf /tmp/req
WORKDIR /repo
# Only what the worker needs at run time is copied in (review SEC-04: it used to mount the whole
# repository, including any .env and the git history). Root-owned, so the worker user cannot
# change its own code. Tests, docs, deploy files and secrets are not in the image.
COPY worker/checkoutlens_core /repo/worker/checkoutlens_core
COPY worker/checkoutlens_detect /repo/worker/checkoutlens_detect
COPY worker/checkoutlens_evidence /repo/worker/checkoutlens_evidence
COPY worker/checkoutlens_extract /repo/worker/checkoutlens_extract
COPY worker/checkoutlens_runner /repo/worker/checkoutlens_runner
COPY worker/checkoutlens_worker /repo/worker/checkoutlens_worker
COPY patternlab/patternlab /repo/patternlab/patternlab
COPY patternlab/scenarios /repo/patternlab/scenarios
COPY journeys /repo/journeys
COPY tests/fixtures/synthetic_data.json /repo/tests/fixtures/synthetic_data.json
COPY scripts/seed_patternlab_target.py /repo/scripts/seed_patternlab_target.py
# Audit evidence (screenshots, DOM snapshots) goes to a named volume here, never into the repo.
RUN mkdir -p /artefacts && chown pwuser:pwuser /artefacts
# Packaging tools are not needed at run time; removing them also removes the old copies of
# certifi, urllib3, msgpack and setuptools that pip carries inside itself.
RUN python3 -m pip uninstall -y --break-system-packages pip setuptools virtualenv wheel 2>/dev/null; \
    apt-get purge -y python3-pip python3-setuptools python3-wheel python3-virtualenv 2>/dev/null; \
    find / -xdev -path /proc -prune -o \( -name "pip" -o -name "virtualenv" \) -path "*-packages/*" -type d -prune -exec rm -rf {} + ; \
    rm -rf /var/lib/apt/lists/* /root/.cache; true
USER pwuser
ENV PYTHONPATH=/repo/worker:/repo/patternlab:/repo/tests/g3 PYTHONDONTWRITEBYTECODE=1
