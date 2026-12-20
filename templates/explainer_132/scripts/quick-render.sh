#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${EXPLAINER_ROOT:-$SCRIPT_DIR/../../../../explainer-video}"
if [[ -z "${EXPLAINER_ROOT:-}" && ! -f "$REPO_ROOT/core/build-film.mjs" ]]; then
  REPO_ROOT="$HOME/.cache/doorlessai/explainer-video"
fi
if [[ ! -f "$REPO_ROOT/core/build-film.mjs" || ! -d "$REPO_ROOT/node_modules/three" || ! -d "$REPO_ROOT/node_modules/playwright-core" ]]; then
  echo "Set EXPLAINER_ROOT to the explainer-video checkout and run npm ci there." >&2
  exit 1
fi
export EXPLAINER_GPU="${EXPLAINER_GPU:-1}"

if [ $# -lt 2 ]; then
  echo "Usage: $0 <style-or-html> <output.mp4> [16:9|9:16]"
  exit 1
fi

TARGET="$1"
OUT_MP4="$2"
ASPECT="${3:-16:9}"

node "$REPO_ROOT/core/build-film.mjs" "$TARGET" --aspect "$ASPECT" --out "$OUT_MP4"
