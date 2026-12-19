#!/usr/bin/env bash
# Generate hash-locked requirement files (*.lock) for every image and the dev tools.
# Needs network access to PyPI, so run it on a machine that has it (not the sealed dev workspace).
#   bash scripts/lock_requirements.sh
# Then review the diff, run the tests, and commit the .lock files. The Dockerfiles install from
# them with --require-hashes (see docs/reproducible-builds.md). Uses the interpreter version CI and
# the images use (Python 3.12) so the resolution matches what is installed.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -c 'import sys; assert sys.version_info[:2] == (3, 12), "run with Python 3.12"'
python3 -m pip install --quiet "pip-tools==7.4.1"
for f in api/requirements.txt worker/requirements.txt patternlab/requirements.txt requirements-dev.txt; do
  out="${f%.txt}.lock"
  python3 -m piptools compile --quiet --generate-hashes --allow-unsafe --strip-extras \
    --no-header --output-file "$out" "$f"
  echo "wrote $out ($(grep -c '^[a-zA-Z0-9]' "$out") packages)"
done
echo "Next: pip-audit --requirement <lock> --no-deps --disable-pip, run the test suite, then commit."
