#!/usr/bin/env bash
# Offload a render job from VPS to Lightning AI Studio with automatic start/stop lifecycle.
# Usage:
#   bash infra/lightning/run_lightning_render.sh <local_project_dir> <remote_cmd> <local_out_dir>
# Optional env:
#   LIGHTNING_STUDIO=movie-life    LIGHTNING_TEAMSPACE=general
#   LIGHTNING_MACHINE=""           (e.g. cpu-4, T4, L4)
#   LIGHTNING_KEEP_RUNNING=0       (set 1 to skip auto-stop on exit)
set -euo pipefail

LOCAL_DIR="${1:?Usage: $0 <local_project_dir> <remote_cmd> <local_out_dir>}"
REMOTE_CMD="${2:?Missing remote command}"
LOCAL_OUT="${3:?Missing local output dir}"

LIGHTNING_BIN="${LIGHTNING_BIN:-/opt/data/.local/bin/lightning}"
STUDIO="${LIGHTNING_STUDIO:-movie-life}"
TEAMSPACE="${LIGHTNING_TEAMSPACE:-general}"
export LIGHTNING_TEAMSPACE="$TEAMSPACE"
MACHINE="${LIGHTNING_MACHINE:-}"
KEEP_RUNNING="${LIGHTNING_KEEP_RUNNING:-0}"

SSH_CFG="${LIGHTNING_SSH_CONFIG:-/opt/data/.ssh/config}"
SSH_HOST="${LIGHTNING_SSH_HOST:-lightning-movie}"
JOB_NAME="$(basename "$LOCAL_DIR")_$(date +%s)"
REMOTE_DIR="~/work/${JOB_NAME}"

# Single source of truth for OAuth rotating login.json (never copy across directories!)
export HOME="/opt/data"
export LIGHTNING_LOGIN_PATH="/opt/data/.lightning/login.json"
CLI_LOCK="/opt/data/.lightning/cli.lock"

lcli() {
  flock "$CLI_LOCK" "$LIGHTNING_BIN" "$@"
}

cleanup() {
  if [ "$KEEP_RUNNING" != "1" ] && [ -x "$LIGHTNING_BIN" ]; then
    echo "[lightning] Auto-stopping studio ${STUDIO} (${TEAMSPACE}) to save credits ..."
    lcli studio stop "$STUDIO" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

if [ -x "$LIGHTNING_BIN" ]; then
  echo "[lightning] Ensuring studio ${STUDIO} (${TEAMSPACE}) is running ..."
  if [ -n "$MACHINE" ]; then
    lcli studio start "$STUDIO" --machine "$MACHINE"
  else
    lcli studio start "$STUDIO"
  fi
fi

# Wait until SSH daemon inside Studio accepts connections (up to 90s after wake)
for attempt in $(seq 1 18); do
  if ssh -F "$SSH_CFG" -o BatchMode=yes -o ConnectTimeout=8 "$SSH_HOST" "true" >/dev/null 2>&1; then
    break
  fi
  sleep 5
done

mkdir -p "$LOCAL_OUT"
echo "[lightning] Syncing $LOCAL_DIR -> ${SSH_HOST}:${REMOTE_DIR} ..."
ssh -F "$SSH_CFG" -o BatchMode=yes "$SSH_HOST" "mkdir -p ${REMOTE_DIR}/out"
tar -C "$LOCAL_DIR" -czf - . | ssh -F "$SSH_CFG" -o BatchMode=yes "$SSH_HOST" "tar -C ${REMOTE_DIR} -xzf -"

echo "[lightning] Running remote command ..."
T0=$(date +%s)
ssh -F "$SSH_CFG" -o BatchMode=yes "$SSH_HOST" "cd ${REMOTE_DIR} && export PATH=\"\$HOME/render-venv/bin:\$PATH\" && ${REMOTE_CMD}"
T1=$(date +%s)
echo "[lightning] Remote finished in $((T1 - T0))s. Pulling outputs ..."

ssh -F "$SSH_CFG" -o BatchMode=yes "$SSH_HOST" "tar -C ${REMOTE_DIR}/out -czf - ." | tar -C "$LOCAL_OUT" -xzf -
ssh -F "$SSH_CFG" -o BatchMode=yes "$SSH_HOST" "rm -rf ${REMOTE_DIR}"
echo "[lightning] Done. Outputs in $LOCAL_OUT"
