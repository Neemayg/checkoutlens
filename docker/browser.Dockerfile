# The browser container: Chromium + Playwright's server, with no application code, no database
# client and no secrets except its own control token. See docs/security-verification.md.
FROM mcr.microsoft.com/playwright/python:v1.64.1-noble@sha256:330d401ae23c905896a0c26c66c36fc971b621519e7b11b435a8328d7bf6e031
# Security updates for the base image's OS packages and its bundled Python tooling (see
# scripts/trivy_summary.py; a newer pinned base is the cleaner fix and a deployment-time task).
RUN apt-get update && apt-get -y upgrade && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --break-system-packages --upgrade certifi filelock msgpack setuptools urllib3
RUN pip install --no-cache-dir --break-system-packages playwright==1.64.1
COPY docker/browser/serve.js docker/browser/entry.sh /browser/
USER pwuser
ENV CL_BROWSER_PORT=3000
CMD ["sh", "/browser/entry.sh"]
