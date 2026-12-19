# API + dashboard image. Same pinned base as the runner (Python 3 is already in it, and
# reusing one digest keeps a single base to review). No browser is started from this
# image: the API only reads the database and queues jobs.
FROM mcr.microsoft.com/playwright/python:v1.64.1-noble@sha256:330d401ae23c905896a0c26c66c36fc971b621519e7b11b435a8328d7bf6e031
# Security updates for the base image's OS packages and its bundled Python tooling (see
# scripts/trivy_summary.py; a newer pinned base is the cleaner fix and a deployment-time task).
RUN apt-get update && apt-get -y upgrade && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --break-system-packages --upgrade certifi filelock msgpack setuptools urllib3 virtualenv
WORKDIR /app
COPY api/requirements.txt /app/requirements.txt
# The scenario list imports PatternLab's scenario definitions, which need its own packages.
COPY patternlab/requirements.txt /app/patternlab-requirements.txt
RUN pip install --no-cache-dir --break-system-packages -r /app/requirements.txt \
      -r /app/patternlab-requirements.txt PyYAML==6.0.3 pillow==13.0.0 \
 && mkdir -p /artefacts && chown pwuser:pwuser /artefacts
COPY api /app/api
COPY worker /app/worker
COPY patternlab /app/patternlab
# Packaging tools are not needed at run time; removing them also removes the old copies of
# certifi, urllib3, msgpack and setuptools that pip carries inside itself.
RUN python3 -m pip uninstall -y --break-system-packages pip setuptools virtualenv wheel 2>/dev/null; \
    apt-get purge -y python3-pip python3-setuptools python3-wheel python3-virtualenv 2>/dev/null; \
    find / -xdev -path /proc -prune -o \( -name "pip" -o -name "virtualenv" \) -path "*-packages/*" -type d -prune -exec rm -rf {} + ; \
    rm -rf /var/lib/apt/lists/* /root/.cache; true
USER pwuser
ENV PYTHONPATH=/app/api:/app/worker:/app/patternlab
EXPOSE 8080
CMD ["python3", "-m", "uvicorn", "--factory", "checkoutlens_api.app:create_app", "--host", "0.0.0.0", "--port", "8080",
     "--no-proxy-headers"]
