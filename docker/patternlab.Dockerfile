# PatternLab image (test profile for the G3 stack). Same pinned base as the runner.
FROM mcr.microsoft.com/playwright/python:v1.66.1-noble@sha256:1d5f6a9023d01cfbde83df74ac04bd7993bdde2ca3533ae78d1d06db8a2bc9f2
# Security updates for the base image's OS packages and its bundled Python tooling (see
# scripts/trivy_summary.py; a newer pinned base is the cleaner fix and a deployment-time task).
RUN apt-get update && apt-get -y upgrade && rm -rf /var/lib/apt/lists/*
# Exact versions with PyPI's hashes (review SEC-06). Made by .github/workflows/lock.yml.
COPY docker/requirements/system.lock docker/requirements/patternlab.lock /tmp/req/
RUN pip install --no-cache-dir --break-system-packages --require-hashes --upgrade -r /tmp/req/system.lock \
 && pip install --no-cache-dir --break-system-packages --require-hashes -r /tmp/req/patternlab.lock \
 && rm -rf /tmp/req
WORKDIR /app
COPY patternlab /app/patternlab
# Packaging tools are not needed at run time; removing them also removes the old copies of
# certifi, urllib3, msgpack and setuptools that pip carries inside itself.
RUN python3 -m pip uninstall -y --break-system-packages pip setuptools virtualenv wheel 2>/dev/null; \
    apt-get purge -y python3-pip python3-setuptools python3-wheel python3-virtualenv 2>/dev/null; \
    find / -xdev -path /proc -prune -o \( -name "pip" -o -name "virtualenv" \) -path "*-packages/*" -type d -prune -exec rm -rf {} + ; \
    rm -rf /var/lib/apt/lists/* /root/.cache; true
USER pwuser
ENV PYTHONPATH=/app/patternlab PATTERNLAB_PROFILE=production
CMD ["python3", "-m", "uvicorn", "patternlab.app:app", "--host", "0.0.0.0", "--port", "3000"]
