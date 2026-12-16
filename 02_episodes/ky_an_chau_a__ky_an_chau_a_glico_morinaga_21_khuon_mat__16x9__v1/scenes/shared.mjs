export const sans = '"DejaVu Sans", Inter, "Noto Sans", sans-serif';
export const serif = '"DejaVu Serif", Georgia, serif';

async function readJson(filename) {
  const response = await fetch(new URL(filename, import.meta.url));
  if (!response.ok) throw new Error(`Cannot load ${filename}: HTTP ${response.status}`);
  return response.json();
}

export async function loadEpisodeScene(id) {
  const [plan, captions] = await Promise.all([
    readJson("template_plan.json"),
    readJson("captions.json"),
  ]);
  const segment = plan.segments.find((scene) => scene.id === id);
  const track = captions.segments[id];
  if (!segment || !track || segment.duration !== track.durationSec) {
    throw new Error(`Scene and caption timing differ for ${id}`);
  }
  const { beatMap, duration } = segment;
  const chapters = beatMap.map((beat) => ({
    title: beat.displayLabel,
    start: beat.localStartSec,
    end: beat.localEndSec,
  }));
  const showCaptions = new URLSearchParams(location.search).get("nocap") !== "1";

  function at(t) {
    const index = Math.max(0, beatMap.findLastIndex((beat) => t >= beat.localStartSec));
    const beat = beatMap[index];
    const elapsed = t - beat.localStartSec;
    const progress = Math.max(0, Math.min(1, elapsed / (beat.localEndSec - beat.localStartSec)));
    return { beat, index, elapsed, progress };
  }

  function draw(stage, t) {
    const { ctx, W, H } = stage;
    const { beat } = at(t);
    const label = beat.displayLabel;
    ctx.save();
    ctx.font = `700 34px ${sans}`;
    const maxWidth = W - 164;
    const width = Math.min(maxWidth, ctx.measureText(label).width) + 52;
    ctx.fillStyle = "rgba(11, 16, 22, 0.90)";
    ctx.fillRect(52, 46, width, 64);
    ctx.fillStyle = "#c56960";
    ctx.fillRect(52, 46, 6, 64);
    stage.drawText(label, 76, 78, {
      family: sans, size: 34, maxWidth, baseline: "middle", color: "#f4f0e8",
    });

    const cue = showCaptions && track.localCues.find((entry) => entry.start <= t && t < entry.end);
    if (cue) {
      const size = 47, lineHeight = 61;
      ctx.font = `600 ${size}px ${sans}`;
      cue.lines.forEach((line, index) => {
        const width = ctx.measureText(line).width + 40;
        const y = H - 116 + (index + 1 - cue.lines.length) * lineHeight;
        ctx.fillStyle = "rgba(10, 13, 18, 0.88)";
        ctx.fillRect((W - width) / 2, y - 30, width, 60);
        stage.drawText(line, W / 2, y, {
          family: sans, size, weight: 600, align: "center", baseline: "middle",
          color: "#fffef9", role: "caption",
        });
      });
    }
    ctx.restore();
  }

  return { duration, chapters, at, draw };
}
