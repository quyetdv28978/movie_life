#!/usr/bin/env bash
# Offload a render job from VPS to Lightning AI Studio (15 GiB RAM, 338 GB disk, optional T4/L4 GPU).
# Usage:
#   bash infra/lightning/run_lightning_render.sh <local_project_dir> <remote_cmd> <local_out_dir>
set -euo pipefail

LOCAL_DIR="${1:?Usage: $0 <local_project_dir> <remote_cmd> <local_out_dir>}"
REMOTE_CMD="${2:?Missing remote command}"
LOCAL_OUT="${3:?Missing local output dir}"

SSH_CFG="${LIGHTNING_SSH_CONFIG:-/opt/data/.ssh/config}"
SSH_HOST="${LIGHTNING_SSH_HOST:-lightning-movie}"
JOB_NAME="$(basename "$LOCAL_DIR")_$(date +%s)"
REMOTE_DIR="~/work/${JOB_NAME}"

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
