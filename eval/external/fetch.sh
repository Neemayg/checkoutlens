#!/usr/bin/env bash
# Download the external wording at pinned commits into $1 (default: eval/external/data, git-ignored).
set -euo pipefail
OUT="${1:-$(dirname "$0")/data}"; mkdir -p "$OUT"
get() {  # url commit path target
  local d; d="$(mktemp -d)"
  git -C "$d" init -q
  git -C "$d" fetch -q --depth 1 --filter=blob:none "$1" "$2"
  git -C "$d" remote add origin "$1"; git -C "$d" config remote.origin.promisor true
  git -C "$d" show "$2:$3" > "$OUT/$4"
  rm -rf "$d"
}
get https://github.com/aruneshmathur/dark-patterns f458f19c4814419acd691f2842d7e1123f14097c \
    data/final-dark-patterns/dark-patterns.csv dark-patterns.csv
get https://github.com/yamanalab/ec-darkpattern 85ea9df31928d5ad6ea0b106316b441c201adbbe \
    dataset/dataset.tsv dataset.tsv
echo "external wording: fetched"
