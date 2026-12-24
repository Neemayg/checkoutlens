#!/usr/bin/env bash
# Write docker/requirements/*.lock: every package an image or a CI job installs, with the exact
# version and the hashes PyPI publishes for it. Needs PyPI, so .github/workflows/lock.yml runs it.
#   bash scripts/lock_requirements.sh            keep existing pins, add what is missing
#   LOCK_UPGRADE=1 bash scripts/lock_requirements.sh   move to the newest allowed versions
set -euo pipefail
cd "$(dirname "$0")/../docker/requirements"
python3 -m pip install --quiet "uv==0.11.32"
for f in *.in; do
  python3 -m uv pip compile --quiet --generate-hashes --python-version 3.12 --python-platform linux \
    --no-header --no-annotate ${LOCK_UPGRADE:+--upgrade} --output-file "${f%.in}.lock" "$f"
  echo "wrote ${f%.in}.lock ($(grep -c '^[a-zA-Z0-9]' "${f%.in}.lock") packages)"
done
