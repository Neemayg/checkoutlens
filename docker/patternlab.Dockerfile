# PatternLab image (test profile for the G3 stack). Same pinned base as the runner.
FROM mcr.microsoft.com/playwright/python:v1.64.1-noble@sha256:330d401ae23c905896a0c26c66c36fc971b621519e7b11b435a8328d7bf6e031
# Security updates for the base image's OS packages and its bundled Python tooling (see
# scripts/trivy_summary.py; a newer pinned base is the cleaner fix and a deployment-time task).
RUN apt-get update && apt-get -y upgrade && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --break-system-packages --upgrade certifi filelock msgpack setuptools urllib3
WORKDIR /app
COPY patternlab/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --break-system-packages -r /app/requirements.txt
COPY patternlab /app/patternlab
USER pwuser
ENV PYTHONPATH=/app/patternlab PATTERNLAB_PROFILE=test
CMD ["python3", "-m", "uvicorn", "patternlab.app:app", "--host", "0.0.0.0", "--port", "3000"]
