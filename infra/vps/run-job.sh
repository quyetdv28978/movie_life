#!/usr/bin/env bash
# B0b on-demand Docker job runner: concurrency=1, disk guard, low CPU/IO priority, auto-cleanup.
set -euo pipefail

# The CĐ2/CĐ3 dispatcher selects a job only after acquiring the shared heavy lock.
if [[ "${1:-}" == "--dispatch-cd23" ]]; then
  shift
  exec 9>>"${MOVIE_LIFE_LOCK:-/opt/data/workspace/movie_life/work/.movie_life_job.lock}"
  flock -n -E 75 9 || exit "$?"
  exec python3 "$(dirname "${BASH_SOURCE[0]}")/cd23-queue.py" "$@" dispatch
fi

DRY_RUN=0
if [[ "${1:-}" == "--dry-run" ]]; then
  DRY_RUN=1
  shift
fi

if [[ $# -lt 2 ]]; then
  echo "Usage: $0 [--dry-run] <episode_id> <compose_service> [command...]" >&2
  exit 2
fi

EPISODE_ID="$1"
SERVICE="$2"
shift 2

if [[ ! "$EPISODE_ID" =~ ^[a-zA-Z0-9._-]+$ ]]; then
  echo "ERROR: Invalid episode_id '$EPISODE_ID' (use alphanumeric, ., _, -)." >&2
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOCK_FILE="${MOVIE_LIFE_LOCK:-/opt/data/workspace/movie_life/work/.movie_life_job.lock}"
MIN_FREE_GB="${MIN_FREE_GB:-14}"

# 1. Enforce concurrency = 1
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  echo "ERROR: Another movie_life job is already running (concurrency=1)." >&2
  exit 1
fi

# 2. Disk guard (keep >= 14GB free for OS/Docker/Vault)
AVAIL_GB=$(df -BG --output=avail "$SCRIPT_DIR" | tail -n 1 | tr -dc '0-9')
if [[ -z "$AVAIL_GB" || "$AVAIL_GB" -lt "$MIN_FREE_GB" ]]; then
  echo "ERROR: Low disk space (${AVAIL_GB:-0}GB free < ${MIN_FREE_GB}GB required). Clean up before running." >&2
  exit 1
fi

WORK_EP="$SCRIPT_DIR/work/$EPISODE_ID"
OUT_EP="$SCRIPT_DIR/out/$EPISODE_ID"
mkdir -p "$WORK_EP/raw" "$WORK_EP/temp" "$OUT_EP"

# 3. Auto-cleanup raw/temp on exit (keep out/<episode_id>)
cleanup() {
  if [[ "${KEEP_TEMP:-0}" != "1" ]]; then
    rm -rf "$WORK_EP/raw" "$WORK_EP/temp"
    rmdir "$WORK_EP" 2>/dev/null || true
  fi
}
trap cleanup EXIT

export EPISODE_ID

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "DRY_RUN OK: episode=$EPISODE_ID service=$SERVICE avail_gb=${AVAIL_GB}GB lock=$LOCK_FILE"
  exit 0
fi

# Verify Docker daemon is reachable (must run on VPS host, not inside hermes container)
if ! docker info >/dev/null 2>&1; then
  echo "ERROR: Docker daemon unreachable. Run this script on the VPS host (outside hermes container)." >&2
  exit 1
fi

# 4. Run on-demand container with low CPU/IO priority; --rm frees 100% RAM on exit
cd "$SCRIPT_DIR"
nice -n 15 ionice -c 3 docker compose --profile job run --rm \
  -e "EPISODE_ID=$EPISODE_ID" \
  "$SERVICE" "$@"
