#!/usr/bin/env bash
# Render the FULL Ngay Que Dai Chien pilot on VPS B0b — one command for AGY.
# Runs inside Docker (2.5 CPU / 4GB RAM, concurrency=1) via run-job.sh.
# Output: infra/vps/out/ngay_que_dai_chien/pilot_ngay_que_dai_chien.mp4
#   (mounted at /out inside the container).
#
# Prerequisites (before running):
#   1. Licensed audio tracks locked in audio_plan.json (Research/AGY) and
#      the files placed in infra/vps/work/ngay_que_dai_chien/audio_assets/
#      as <slot>.wav (e.g. bgm_taiko_intro.wav). Without them the render
#      FAILS at the audio gate — it never renders a muted pilot.
#   2. This branch merged to main (or run from this worktree).
#
# Extra args are passed through to render_pilot.py, e.g.:
#   ./render_pilot.sh --synth-audio   # smoke test only, NOT the submission
set -euo pipefail

cd "$(dirname "$0")/../../infra/vps"

AUDIO_ARGS=(--audio-dir /work/ngay_que_dai_chien/audio_assets)
OVERLAY_ARGS=(--overlays-dir /tmp/ngay_que_overlays --generate-overlays)
for arg in "$@"; do
  if [[ "$arg" == "--synth-audio" || "$arg" == "--audio-dir" ]]; then
    AUDIO_ARGS=()
  fi
  if [[ "$arg" == "--overlays-dir" ]]; then
    OVERLAY_ARGS=()
  fi
done

./run-job.sh ngay_que_dai_chien pilot-render \
  --out /out/ngay_que_dai_chien/pilot_ngay_que_dai_chien.mp4 \
  "${AUDIO_ARGS[@]}" \
  "${OVERLAY_ARGS[@]}" \
  "$@"
