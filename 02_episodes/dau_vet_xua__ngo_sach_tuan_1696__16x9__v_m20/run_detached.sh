#!/bin/sh
set -eu
episode=$(CDPATH="" cd "$(dirname "$0")" && pwd)
root=/opt/data/workspace/movie_life
out="$episode/out"
mkdir -p "$out"
exec 8>>"$out/launch.lock"
flock -n 8 || exit 75
export COMPOSE_PROJECT_NAME=movie_life_m20_10417
export COMPOSE_FILE="$root/infra/vps/docker-compose.yml:$out/compose.json"
python3 - "$root" "$out" <<'PY'
import json
import os
from pathlib import Path
import subprocess
import sys

root, output = map(Path, sys.argv[1:])
current = json.loads(subprocess.check_output(["docker", "inspect", os.environ["HOSTNAME"]], timeout=10))[0]
mounts = {m["Destination"]: Path(m["Source"]) for m in current["Mounts"]}
runtime = mounts["/opt/agy-runtime"]
tool = ".local/share/uv/tools/modal"
service = {
    "image": current["Config"]["Image"], "entrypoint": ["/bin/sh"],
    "user": f"{os.getuid()}:{os.getgid()}", "working_dir": str(root),
    "cpus": 2.5, "mem_limit": "4g", "memswap_limit": "5g",
    "environment": {"PYTHONUNBUFFERED": "1", "MODAL_CONFIG_PATH": "/opt/agy-runtime/.modal.toml",
                    "PYTHONPATH": str(root/"src"), "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "2"},
    "volumes": [
        f"{mounts['/opt/data'] / 'workspace'}:/opt/data/workspace",
        f"{runtime / tool}:/opt/agy-runtime/{tool}:ro",
        f"{runtime / '.modal.toml'}:/opt/agy-runtime/.modal.toml:ro",
    ],
}
(output/"compose.json").write_text(json.dumps({"services": {"m20-job": service}}))
PY
printf 'queued_at=%s ep_id=ngo_sach_tuan_1696 task=10417\n' "$(date -u +%FT%TZ)"
guard="$root/infra/vps/run-job.sh"
while :; do
  [ "$(df -B1 --output=avail "$episode" | tail -1)" -ge 15032385536 ] || { echo "M-04: <14 GiB free"; exit 1; }
  status=$(python3 "$root/infra/vps/cd23-queue.py" --root "$root" status)
  if printf '%s' "$status" | python3 -c 'import json,sys; rows=json.load(sys.stdin); sys.exit(0 if any(row["status"] in ("queued","running") for row in rows) else 1)'; then
    sleep 12
    continue
  fi
  set +e
  bash "$guard" ngo_sach_tuan_1696_m20 m20-job "$episode/render_job.sh" >>"$out/render_attempt.log" 2>&1
  rc=$?
  set -e
  if [ "$rc" -eq 0 ] || ! tail -10 "$out/render_attempt.log" | grep -Fq 'ERROR: Another movie_life job is already running'; then
    printf 'end=%s exit=%s\n' "$(date -u +%FT%TZ)" "$rc"
    exit "$rc"
  fi
  sleep 12
done
