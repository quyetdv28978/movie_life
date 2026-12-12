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
# lightning CLI has no --teamspace flag after `studio start/stop` (exit 2);
# it reads the teamspace from the environment instead.
export LIGHTNING_TEAMSPACE="$TEAMSPACE"
MACHINE="${LIGHTNING_MACHINE:-}"
KEEP_RUNNING="${LIGHTNING_KEEP_RUNNING:-0}"

SSH_CFG="${LIGHTNING_SSH_CONFIG:-/opt/data/.ssh/config}"
SSH_HOST="${LIGHTNING_SSH_HOST:-lightning-movie}"
JOB_NAME="$(basename "$LOCAL_DIR")_$(date +%s)"
REMOTE_DIR="~/work/${JOB_NAME}"

# Ensure HOME sees /opt/data/.lightning/login.json
export HOME="${HOME:-/opt/data}"
if [ ! -f "$HOME/.lightning/login.json" ] && [ -f /opt/data/.lightning/login.json ]; then
  mkdir -p "$HOME/.lightning"
  cp /opt/data/.lightning/login.json "$HOME/.lightning/login.json"
  chmod 600 "$HOME/.lightning/login.json"
fi

STARTED_BY_US=0
cleanup() {
  if [ "$KEEP_RUNNING" != "1" ] && [ -x "$LIGHTNING_BIN" ]; then
    echo "[lightning] Auto-stopping studio ${STUDIO} (${TEAMSPACE}) to save credits ..."
    "$LIGHTNING_BIN" studio stop "$STUDIO" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

if [ -x "$LIGHTNING_BIN" ]; then
  echo "[lightning] Ensuring studio ${STUDIO} (${TEAMSPACE}) is running ..."
  if [ -n "$MACHINE" ]; then
    "$LIGHTNING_BIN" studio start "$STUDIO" --machine "$MACHINE"
  else
    "$LIGHTNING_BIN" studio start "$STUDIO"
  fi
  STARTED_BY_US=1
fi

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
