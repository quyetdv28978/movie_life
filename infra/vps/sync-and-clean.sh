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
Usage: RCLONE_REMOTE='gdrive:movie_life/out' $0 <episode_id> [--project "<Project Name>"] [--episode-dir "<Episode Folder Name>"] [--qc-task-id ID] [--dry-run]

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

if [[ ! "$EPISODE_ID" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]]; then
  echo "ERROR: Invalid episode_id '$EPISODE_ID'." >&2
  exit 2
fi

PROJECT_NAME="${DRIVE_PROJECT:-}"
EPISODE_DIR="${DRIVE_EPISODE_DIR:-}"
DRY_RUN=0
QC_TASK_ID=""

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
    --qc-task-id)
      [[ $# -ge 2 && "$2" =~ ^[1-9][0-9]*$ ]] || { echo "ERROR: --qc-task-id requires a positive ID" >&2; exit 2; }
      QC_TASK_ID="$2"
      shift 2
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
  case "$EPISODE_ID" in
    food_en_*|origin_plate_*|the_origin_plate_*|bong_da_vi_*)
      echo "ERROR: Kênh đã ngừng sản xuất; dừng CĐ6 mới" >&2
      exit 1
      ;;
  esac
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
  echo "[DRY-RUN] Would copy $OUT_EP to $DEST_EP, verify remote SHA-256 and clean"
  echo "[DRY-RUN] Would clean: $WORK_EP${REPO_WORK_EP:+ $REPO_WORK_EP}"
  exit 0
fi

exec 9>"${OUT_EP}.cd6.lock"
flock -n 9 || { echo "ERROR: CĐ6 đang chạy cho $EPISODE_ID" >&2; exit 1; }
cd5_handoff() {
  python3 - "$EPISODE_ID" "$QC_TASK_ID" "$QC_SHA" "${1:-}" "$EPISODE_DIR" "$PROJECT_NAME" <<'PY'
import json
from pathlib import Path
import runpy
import subprocess
import sys

ep_id, task_id, sha, drive_id, title, project = sys.argv[1:]
cli = runpy.run_path("/opt/data/.local/bin/muse-ctl")
_, token = cli["_find_hub_credentials"]()
payload = {"qc_video_task_id": int(task_id), "mp4_sha256": sha, "title": title[:300]}
if drive_id:
    payload["drive_file_id"] = drive_id
if not token:
    sys.exit("ERROR: Thiếu Hub Token cho cổng CĐ5")
url = f"http://127.0.0.1:8795/api/pipeline/episodes/{ep_id}/cd5-handoff"
config = (
    f"url = {json.dumps(url)}\n"
    f"header = {json.dumps('Authorization: Bearer ' + token)}\n"
    'header = "Content-Type: application/json"\n'
    f"data = {json.dumps(json.dumps(payload))}\n"
)
curl = ["curl", "--silent", "--show-error", "--fail-with-body", "--max-time", "20", "--config", "-"]
if Path("/.dockerenv").exists():
    import shlex

    curl = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "vps", shlex.join(curl)]
response = subprocess.run(curl, input=config, capture_output=True, text=True, timeout=30)
if response.returncode:
    sys.exit(f"ERROR: Cổng CĐ5 ({response.returncode}) {response.stdout.strip() or response.stderr.strip()}")
result = json.loads(response.stdout)
if not result.get("ok"):
    sys.exit("ERROR: Chưa xác nhận cổng CĐ5")
if drive_id and result["status"] == "not_uploaded":
    from datetime import datetime, timedelta, timezone

    schedule = cli["call_hub"]("lich_hom_nay_upsert", {
        "agent": "agy", "entry_id": f"approve-{ep_id}",
        "date": datetime.now(timezone(timedelta(hours=7))).date().isoformat(),
        "video_title": title[:200], "platform": f"YouTube · {project}"[:80],
        "time": "Trong ngày", "status": "Chờ duyệt", "need_quyet": True,
        "quyet_type": "approve", "owner_role": "quyet",
        "url": result["review_drive_url"], "note": f"CĐ5 #{task_id} · SHA-256 {sha}",
    })
    if not schedule.get("ok"):
        sys.exit("ERROR: Chưa ghi mục Chờ duyệt trên /lich-hom-nay")
if drive_id:
    print(result["review_drive_url"])
PY
}

if [[ "$REMOTE" == *:* ]]; then
  [[ -n "$QC_TASK_ID" ]] || { echo "ERROR: Cần phiếu CĐ5 ĐẠT cho CĐ6 chính thức" >&2; exit 1; }
  CANONICAL_NAME="$EPISODE_ID.mp4"
  if [[ ! -f "$OUT_EP/$CANONICAL_NAME" && ! -f "$OUT_EP/01_Video_MP4/$CANONICAL_NAME" ]]; then
    CANONICAL_NAME="${EPISODE_ID}_episode.mp4"
  fi
  CANONICAL="$OUT_EP/$CANONICAL_NAME"
  [[ -f "$CANONICAL" ]] || CANONICAL="$OUT_EP/01_Video_MP4/$CANONICAL_NAME"
  [[ -s "$CANONICAL" && ! -L "$CANONICAL" ]] || { echo "ERROR: Thiếu MP4 canonical" >&2; exit 1; }
  QC_SHA="$(sha256sum < "$CANONICAL")"
  QC_SHA="${QC_SHA%% *}"
  cd5_handoff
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
  if [[ -e "$OUT_EP/$bucket/$base" || -L "$OUT_EP/$bucket/$base" ]]; then
    echo "ERROR: Trùng đường dẫn staging: $bucket/$base" >&2
    exit 1
  fi
  mv "$path" "$OUT_EP/$bucket/$base"
done

# Retain CĐ1 source images (+ beat_map/manifest if only in work/) on Drive before cleaning work/ (#2897)
if [[ -n "$CD1_SRC" && ! -d "$OUT_EP/04_Anh_Review/cd1_images" ]]; then
  cp -a "$CD1_SRC" "$OUT_EP/04_Anh_Review/cd1_images"
fi
for work_cand in "$WORK_EP" "$REPO_WORK_EP"; do
  for meta_f in beat_map.json manifest_cd1.json incoming/manifest_cd1.json; do
    if [[ -f "$work_cand/$meta_f" && ! -f "$OUT_EP/03_Kich_Ban_Code/${meta_f##*/}" ]]; then
      cp -a "$work_cand/$meta_f" "$OUT_EP/03_Kich_Ban_Code/${meta_f##*/}"
    fi
  done
done
if [[ -n "${QC_SHA:-}" ]]; then
  other_video="$(find "$OUT_EP/01_Video_MP4" -type f \
    \( -iname '*.mp4' -o -iname '*.mkv' -o -iname '*.mov' -o -iname '*.webm' \) \
    ! -path "$OUT_EP/01_Video_MP4/$CANONICAL_NAME" -print -quit)"
  [[ -z "$other_video" ]] || { echo "ERROR: Gói còn video cần CĐ5 riêng: $other_video" >&2; exit 1; }
fi

if [[ -n "$(find "$OUT_EP" ! -type f ! -type d -print -quit)" ]]; then
  echo "ERROR: Gói CĐ6 chứa tệp đặc biệt hoặc liên kết" >&2
  exit 1
fi
MANIFEST="$(mktemp)"
trap 'rm -f -- "$MANIFEST"' EXIT
find "$OUT_EP" -type f -print0 > "$MANIFEST"
[[ -s "$MANIFEST" ]] || { echo "ERROR: Gói CĐ6 rỗng" >&2; exit 1; }

"$RCLONE_BIN" "${RCLONE_ARGS[@]}" copy "$OUT_EP" "$DEST_EP" --checksum --transfers 2 --stats-one-line -v
while IFS= read -r -d '' path; do
  relative="${path#"$OUT_EP"/}"
  local_sha="$(sha256sum < "$path")"
  drive_sha="$("$RCLONE_BIN" "${RCLONE_ARGS[@]}" cat "$DEST_EP/$relative" | sha256sum)"
  if [[ "$local_sha" != "$drive_sha" ]]; then
    echo "ERROR: SHA-256 nguồn/đích không khớp: $relative" >&2
    exit 1
  fi
done < "$MANIFEST"
if [[ -n "${QC_SHA:-}" ]]; then
  [[ "$(sha256sum < "$OUT_EP/01_Video_MP4/$CANONICAL_NAME")" == "$QC_SHA  -" ]] || exit 1
  if [[ "$REMOTE" == gdrive:* ]]; then
    DRIVE_FILE_ID="$("$RCLONE_BIN" "${RCLONE_ARGS[@]}" lsjson --stat "$DEST_EP/01_Video_MP4/$CANONICAL_NAME" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("ID", ""))')"
    [[ "$DRIVE_FILE_ID" =~ ^[a-zA-Z0-9_-]+$ ]] || { echo "ERROR: Thiếu Drive ID cho MP4 đã verify" >&2; exit 1; }
    cd5_handoff "$DRIVE_FILE_ID"
  fi
  echo "SHA-256 MP4: $QC_SHA"
fi

rm -rf "$WORK_EP"
if [[ -d "$REPO_WORK_EP" ]]; then
  rm -rf "$REPO_WORK_EP"
fi
rm -rf -- "$OUT_EP"

echo "Synced and cleaned episode '$EPISODE_ID' -> $DEST_EP"
if [[ "$REMOTE" == *:* ]]; then
  echo "Drive links:"
  for sub in "" "/01_Video_MP4" "/02_Phu_De" "/03_Kich_Ban_Code" "/04_Anh_Review"; do
    folder_id="$("$RCLONE_BIN" "${RCLONE_ARGS[@]}" lsjson --stat "$DEST_EP$sub" 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin).get("ID", ""))' 2>/dev/null || true)"
    if [[ "$folder_id" =~ ^[a-zA-Z0-9_-]+$ && "$REMOTE" == gdrive:* ]]; then
      echo "  ${sub:-/}: https://drive.google.com/drive/folders/$folder_id"
    fi
  done
fi
