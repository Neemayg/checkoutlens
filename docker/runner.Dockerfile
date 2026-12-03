# Runner/worker image. Uses the image's own Playwright and browsers.
FROM mcr.microsoft.com/playwright/python:v1.64.1-noble@sha256:330d401ae23c905896a0c26c66c36fc971b621519e7b11b435a8328d7bf6e031
RUN pip install --no-cache-dir --break-system-packages \
      pydantic==2.13.5 PyYAML==6.0.3 "psycopg[binary]==3.3.8" uvicorn==0.54.0 \
      starlette==1.7.0 jinja2==3.1.6 python-multipart==0.0.32
WORKDIR /repo
USER pwuser
ENV PYTHONPATH=/repo/worker:/repo/patternlab:/repo/tests/g3
