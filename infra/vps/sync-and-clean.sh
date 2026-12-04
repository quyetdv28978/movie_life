#!/usr/bin/env bash
# Push finished episode output to Google Drive / R2 via rclone using the
# standard project/episode/category folder structure and clean local disk.
#
# Standard Drive structure (under $RCLONE_REMOTE, e.g. gdrive:movie_life/out):
#   <Project>/
#     <EpisodeDir>/
#       01_Video_MP4/      # .mp4 / .mkv / .mov / .webm / shorts/
#       02_Phu_De/         # .ass / .srt / .vtt / .sub / subtitles/
#       03_Kich_Ban_Code/  # *_script.json, *.json, .py, .sh, .md, .txt, .yaml, code/
#       04_Anh_Review/     # cd1_images/, thumbnails/, review_frames/, images/, .png/.jpg/.webp
set -euo pipefail

usage() {
  cat >&2 <<EOF
Usage: RCLONE_REMOTE='gdrive:movie_life/out' $0 <episode_id> [--project "<Project Name>"] [--episode-dir "<Episode Folder Name>"] [--dry-run]

Environment overrides:
  RCLONE_REMOTE      Target remote root (e.g. gdrive:movie_life/out)
  RCLONE_CONFIG      Path to rclone.conf (optional if configured globally)
  RCLONE_BIN         Path to rclone binary (default: rclone or /opt/data/.local/bin/rclone)
  DRIVE_PROJECT      Default project folder name (overridden by --project)
  DRIVE_EPISODE_DIR  Default episode folder name (overridden by --episode-dir)
EOF
}

if [[ $# -lt 1 ]]; then
  usage
  exit 2
fi

EPISODE_ID="$1"
shift

if [[ ! "$EPISODE_ID" =~ ^[a-zA-Z0-9._-]+$ ]]; then
  echo "ERROR: Invalid episode_id '$EPISODE_ID'." >&2
  exit 2
fi

PROJECT_NAME="${DRIVE_PROJECT:-}"
EPISODE_DIR="${DRIVE_EPISODE_DIR:-}"
DRY_RUN=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --project)
      [[ $# -ge 2 ]] || { echo "ERROR: --project requires a value" >&2; exit 2; }
      PROJECT_NAME="$2"
      shift 2
      ;;
    --episode-dir)
      [[ $# -ge 2 ]] || { echo "ERROR: --episode-dir requires a value" >&2; exit 2; }
      EPISODE_DIR="$2"
      shift 2
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "ERROR: Unknown argument '$1'." >&2
      usage
      exit 2
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Load local .env (RCLONE_REMOTE, RCLONE_CONFIG) if present and not already set
_CALLER_REMOTE="${RCLONE_REMOTE:-}"
_CALLER_CONFIG="${RCLONE_CONFIG:-}"
if [[ -f "$SCRIPT_DIR/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$SCRIPT_DIR/.env"
  set +a
fi
[[ -n "$_CALLER_REMOTE" ]] && RCLONE_REMOTE="$_CALLER_REMOTE"
[[ -n "$_CALLER_CONFIG" ]] && RCLONE_CONFIG="$_CALLER_CONFIG"
# Do not pass RCLONE_CONFIG when targeting a local filesystem path
if [[ "${RCLONE_REMOTE:-}" != *:* ]]; then
  RCLONE_CONFIG=""
fi

REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
OUT_EP="${OUT_ROOT:-$SCRIPT_DIR/out}/$EPISODE_ID"
WORK_EP="${WORK_ROOT:-$SCRIPT_DIR/work}/$EPISODE_ID"
REPO_WORK_EP="${REPO_WORK_ROOT:-$REPO_ROOT/work}/$EPISODE_ID"
REMOTE="${RCLONE_REMOTE:-}"

if [[ -z "$REMOTE" ]]; then
  echo "ERROR: Set RCLONE_REMOTE (e.g. gdrive:movie_life/out or r2:movie-life/out)." >&2
  exit 2
fi

if [[ ! -d "$OUT_EP" ]]; then
  echo "ERROR: Output directory not found: $OUT_EP" >&2
  exit 1
fi

# Auto-detect project_name / drive_episode_dir from episode_metadata.json if unset
META_FILE="$OUT_EP/episode_metadata.json"
if [[ ! -f "$META_FILE" && -f "$OUT_EP/03_Kich_Ban_Code/episode_metadata.json" ]]; then
  META_FILE="$OUT_EP/03_Kich_Ban_Code/episode_metadata.json"
fi
if [[ -f "$META_FILE" ]] && command -v python3 >/dev/null 2>&1; then
  if [[ -z "$PROJECT_NAME" ]]; then
    PROJECT_NAME="$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1],encoding="utf-8")); print(d.get("drive_project") or d.get("project_name") or "")' "$META_FILE" 2>/dev/null || true)"
  fi
  if [[ -z "$EPISODE_DIR" ]]; then
    EPISODE_DIR="$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1],encoding="utf-8")); print(d.get("drive_episode_dir") or d.get("episode_dir") or "")' "$META_FILE" 2>/dev/null || true)"
  fi
fi

# Prefix-based defaults for known series
if [[ -z "$PROJECT_NAME" ]]; then
  case "$EPISODE_ID" in
    an_xua_*) PROJECT_NAME="Án xưa Việt Nam" ;;
    le_chi_vien*) PROJECT_NAME="Lệ Chi Viên" ;;
    food_en_*|origin_plate_*) PROJECT_NAME="The Origin Plate" ;;
    ky_an_chau_a_*) PROJECT_NAME="Ky_An_Chau_A" ;;
    *)
      echo "WARN: --project not specified and could not be inferred; using 'Khác'." >&2
      PROJECT_NAME="Khác"
      ;;
  esac
fi

if [[ -z "$EPISODE_DIR" ]]; then
  EPISODE_DIR="$EPISODE_ID"
fi

# Reject path traversal characters
if [[ "$PROJECT_NAME" == *"/"* || "$PROJECT_NAME" == *".."* || "$EPISODE_DIR" == *"/"* || "$EPISODE_DIR" == *".."* ]]; then
  echo "ERROR: Invalid project or episode folder name ('$PROJECT_NAME' / '$EPISODE_DIR')." >&2
  exit 2
fi

RCLONE_BIN="${RCLONE_BIN:-$(command -v rclone || echo /opt/data/.local/bin/rclone)}"
if [[ ! -x "$RCLONE_BIN" ]]; then
  echo "ERROR: rclone binary not found at '$RCLONE_BIN'." >&2
  exit 1
fi

RCLONE_ARGS=()
if [[ -n "${RCLONE_CONFIG:-}" ]]; then
  RCLONE_ARGS+=(--config "$RCLONE_CONFIG")
fi

# Validate remote unless it is a local path (for dry-run/tests)
if [[ "$REMOTE" == *:* ]]; then
  REMOTE_NAME="${REMOTE%%:*}:"
  if ! "$RCLONE_BIN" "${RCLONE_ARGS[@]}" listremotes | grep -qx "$REMOTE_NAME"; then
    echo "ERROR: rclone remote '$REMOTE_NAME' not configured. Run 'rclone config' first." >&2
    exit 1
  fi
fi

classify_item() {
  local name="$1"
  local is_dir="$2"
  case "$name" in
    01_Video_MP4|02_Phu_De|03_Kich_Ban_Code|04_Anh_Review)
      echo "SKIP"
      return
      ;;
  esac
  if [[ "$is_dir" == "1" ]]; then
    case "$name" in
      shorts) echo "01_Video_MP4" ;;
      subtitles|phu_de) echo "02_Phu_De" ;;
      code|scripts|kich_ban) echo "03_Kich_Ban_Code" ;;
      thumbnails|review_frames|images|anh|cd1_images) echo "04_Anh_Review" ;;
      *) echo "03_Kich_Ban_Code" ;;
    esac
  else
    case "${name,,}" in
      *.mp4|*.mkv|*.mov|*.webm) echo "01_Video_MP4" ;;
      *.ass|*.srt|*.vtt|*.sub) echo "02_Phu_De" ;;
      *.json|*.py|*.sh|*.md|*.txt|*.yaml|*.yml|*.toml|*.csv) echo "03_Kich_Ban_Code" ;;
      *.png|*.jpg|*.jpeg|*.webp|*.gif) echo "04_Anh_Review" ;;
      *) echo "03_Kich_Ban_Code" ;;
    esac
  fi
}

DEST_PROJECT="${REMOTE%/}/$PROJECT_NAME"
DEST_EP="$DEST_PROJECT/$EPISODE_DIR"

CD1_SRC=""
for cand_dir in "$WORK_EP/cd1_images" "$REPO_WORK_EP/cd1_images"; do
  if [[ -d "$cand_dir" ]] && [[ -n "$(ls -A "$cand_dir" 2>/dev/null || true)" ]]; then
    CD1_SRC="$cand_dir"
    break
  fi
done

echo "Destination: $DEST_EP"
if [[ "$DRY_RUN" == "1" ]]; then
  echo "[DRY-RUN] Planned folder classification for $OUT_EP:"
  shopt -s nullglob
  for path in "$OUT_EP"/*; do
    base="$(basename "$path")"
    is_dir=0
    [[ -d "$path" ]] && is_dir=1
    bucket="$(classify_item "$base" "$is_dir")"
    if [[ "$bucket" == "SKIP" ]]; then
      echo "  [KEEP] $base/"
    else
      echo "  $base -> $bucket/$base"
    fi
  done
  if [[ -n "$CD1_SRC" && ! -d "$OUT_EP/cd1_images" && ! -d "$OUT_EP/04_Anh_Review/cd1_images" ]]; then
    echo "  [STAGE FROM WORK] $CD1_SRC -> 04_Anh_Review/cd1_images"
  fi
  echo "[DRY-RUN] Would run: $RCLONE_BIN move $OUT_EP $DEST_EP --delete-empty-src-dirs"
  echo "[DRY-RUN] Would clean: $WORK_EP${REPO_WORK_EP:+ $REPO_WORK_EP}"
  exit 0
fi

# Organize files locally into the 4 standard subfolders before upload
mkdir -p \
  "$OUT_EP/01_Video_MP4" \
  "$OUT_EP/02_Phu_De" \
  "$OUT_EP/03_Kich_Ban_Code" \
  "$OUT_EP/04_Anh_Review"

shopt -s nullglob
for path in "$OUT_EP"/*; do
  base="$(basename "$path")"
  is_dir=0
  [[ -d "$path" ]] && is_dir=1
  bucket="$(classify_item "$base" "$is_dir")"
  if [[ "$bucket" == "SKIP" ]]; then
    continue
  fi
  mv "$path" "$OUT_EP/$bucket/$base"
done

# Retain CĐ1 source images (+ beat_map/manifest if only in work/) on Drive before cleaning work/ (#2897)
if [[ -n "$CD1_SRC" && ! -d "$OUT_EP/04_Anh_Review/cd1_images" ]]; then
  cp -a "$CD1_SRC" "$OUT_EP/04_Anh_Review/cd1_images"
fi
for work_cand in "$WORK_EP" "$REPO_WORK_EP"; do
  for meta_f in beat_map.json manifest_cd1.json; do
    if [[ -f "$work_cand/$meta_f" && ! -f "$OUT_EP/03_Kich_Ban_Code/$meta_f" ]]; then
      cp -a "$work_cand/$meta_f" "$OUT_EP/03_Kich_Ban_Code/$meta_f"
    fi
  done
done

"$RCLONE_BIN" "${RCLONE_ARGS[@]}" move "$OUT_EP" "$DEST_EP" --delete-empty-src-dirs --stats-one-line -v
rm -rf "$WORK_EP"
if [[ -d "$REPO_WORK_EP" ]]; then
  rm -rf "$REPO_WORK_EP"
fi

echo "Synced and cleaned episode '$EPISODE_ID' -> $DEST_EP"
if [[ "$REMOTE" == *:* ]]; then
  echo "Drive links:"
  for sub in "" "/01_Video_MP4" "/02_Phu_De" "/03_Kich_Ban_Code" "/04_Anh_Review"; do
    link="$("$RCLONE_BIN" "${RCLONE_ARGS[@]}" link "$DEST_EP$sub" 2>/dev/null || true)"
    if [[ -n "$link" ]]; then
      echo "  ${sub:-/}: $link"
    fi
  done
fi
