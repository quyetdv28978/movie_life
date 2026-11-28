#!/usr/bin/env bash
# Push finished episode output to Google Drive / R2 via rclone and clean local disk.
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: RCLONE_REMOTE='gdrive:movie_life/out' $0 <episode_id>" >&2
  exit 2
fi

EPISODE_ID="$1"
if [[ ! "$EPISODE_ID" =~ ^[a-zA-Z0-9._-]+$ ]]; then
  echo "ERROR: Invalid episode_id '$EPISODE_ID'." >&2
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Load local .env (RCLONE_REMOTE, RCLONE_CONFIG) if present and not already set
if [[ -f "$SCRIPT_DIR/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$SCRIPT_DIR/.env"
  set +a
fi
OUT_EP="$SCRIPT_DIR/out/$EPISODE_ID"
WORK_EP="$SCRIPT_DIR/work/$EPISODE_ID"
REMOTE="${RCLONE_REMOTE:-}"

if [[ -z "$REMOTE" ]]; then
  echo "ERROR: Set RCLONE_REMOTE (e.g. gdrive:movie_life/out or r2:movie-life/out)." >&2
  exit 2
fi

if [[ ! -d "$OUT_EP" ]]; then
  echo "ERROR: Output directory not found: $OUT_EP" >&2
  exit 1
fi

REMOTE_NAME="${REMOTE%%:*}:"
if ! rclone listremotes | grep -qx "$REMOTE_NAME"; then
  echo "ERROR: rclone remote '$REMOTE_NAME' not configured. Run 'rclone config' first." >&2
  exit 1
fi

rclone move "$OUT_EP" "$REMOTE/$EPISODE_ID" --delete-empty-src-dirs --stats-one-line -v
rm -rf "$WORK_EP"
echo "Synced and cleaned episode '$EPISODE_ID' -> $REMOTE/$EPISODE_ID"
