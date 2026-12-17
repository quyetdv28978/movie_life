#!/bin/sh
set -eu
episode=$(CDPATH="" cd "$(dirname "$0")" && pwd)
studio=/opt/data/workspace/explainer-video
python=/opt/agy-runtime/.local/share/uv/tools/modal/bin/python
export PATH="/opt/hermes/tools/ffmpeg-9.0.1-linux-x64/bin:$PATH"
printf 'start=%s runner=ModalT4 task=10417\n' "$(date -u +%FT%TZ)"
if [ ! -s "$episode/out/m20_unburned.mp4" ] || [ ! -s "$episode/out/modal_render_report.json" ]; then
  "$python" "$studio/run_modal_mix.py" "$episode/template_plan.json" --parallel-segments
  mv "$episode/out/render_report.json" "$episode/out/modal_render_report.json"
fi
"$python" "$episode/finish_render.py"
