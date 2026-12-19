# Runner/worker image. Playwright's Python package is pinned to the image's own
# version (1.64.1), which matches the browsers the image ships.
FROM mcr.microsoft.com/playwright/python:v1.64.1-noble@sha256:330d401ae23c905896a0c26c66c36fc971b621519e7b11b435a8328d7bf6e031
# Security updates for the base image's OS packages and its bundled Python tooling (see
# scripts/trivy_summary.py; a newer pinned base is the cleaner fix and a deployment-time task).
RUN apt-get update && apt-get -y upgrade && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --break-system-packages --upgrade certifi filelock msgpack setuptools urllib3
RUN pip install --no-cache-dir --break-system-packages \
      playwright==1.64.1 pydantic==2.13.5 PyYAML==6.0.3 "psycopg[binary]==3.3.8" uvicorn==0.54.0 \
      starlette==1.7.0 jinja2==3.1.6 python-multipart==0.0.32 pillow==13.0.0
WORKDIR /repo
# Audit evidence (screenshots, DOM snapshots) goes to a named volume here, never into the repo.
RUN mkdir -p /artefacts && chown pwuser:pwuser /artefacts
USER pwuser
ENV PYTHONPATH=/repo/worker:/repo/patternlab:/repo/tests/g3
