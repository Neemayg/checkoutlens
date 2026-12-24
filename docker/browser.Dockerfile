# The browser container: Chromium + Playwright's server, with no application code, no database
# client and no secrets except its own control token. See docs/security-verification.md.
FROM mcr.microsoft.com/playwright/python:v1.64.1-noble@sha256:330d401ae23c905896a0c26c66c36fc971b621519e7b11b435a8328d7bf6e031
# Security updates for the base image's OS packages and its bundled Python tooling (see
# scripts/trivy_summary.py; a newer pinned base is the cleaner fix and a deployment-time task).
RUN apt-get update && apt-get -y upgrade && rm -rf /var/lib/apt/lists/*
# Exact versions with PyPI's hashes (review SEC-06). Made by .github/workflows/lock.yml.
COPY docker/requirements/system.lock docker/requirements/browser.lock /tmp/req/
RUN pip install --no-cache-dir --break-system-packages --require-hashes --upgrade -r /tmp/req/system.lock \
 && pip install --no-cache-dir --break-system-packages --require-hashes -r /tmp/req/browser.lock \
 && rm -rf /tmp/req
COPY docker/browser/serve.js docker/browser/entry.sh /browser/
# Packaging tools are not needed at run time; removing them also removes the old copies of
# certifi, urllib3, msgpack and setuptools that pip carries inside itself.
RUN python3 -m pip uninstall -y --break-system-packages pip setuptools virtualenv wheel 2>/dev/null; \
    apt-get purge -y python3-pip python3-setuptools python3-wheel python3-virtualenv 2>/dev/null; \
    find / -xdev -path /proc -prune -o \( -name "pip" -o -name "virtualenv" \) -path "*-packages/*" -type d -prune -exec rm -rf {} + ; \
    rm -rf /var/lib/apt/lists/* /root/.cache; true
USER pwuser
ENV CL_BROWSER_PORT=3000
CMD ["sh", "/browser/entry.sh"]
