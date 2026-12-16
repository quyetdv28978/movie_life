export const sans = '"DejaVu Sans", Inter, "Noto Sans", sans-serif';
export const serif = '"DejaVu Serif", Georgia, serif';

async function readInput(filename) {
  const response = await fetch(new URL(filename, import.meta.url));
  if (!response.ok) throw new Error(`Cannot load ${filename}: HTTP ${response.status}`);
  return response;
}

function assTimeMs(time) {
  const [hours, minutes, seconds] = time.split(":").map(Number);
  return Math.round((hours * 3600 + minutes * 60 + seconds) * 1000);
}

function assCues(input) {
  return input.split(/\r?\n/).filter((line) => line.startsWith("Dialogue:")).map((line) => {
    const fields = line.split(",");
    return {
      start: assTimeMs(fields[1]),
      end: assTimeMs(fields[2]),
      lines: fields.slice(9).join(",").replace(/\{[^}]*\}/g, "").split(/\\[Nn]/),
    };
  });
}

export async function loadEpisodeScene(id) {
  const showCaptions = new URLSearchParams(location.search).get("nocap") !== "1";
  const [plan, subtitles] = await Promise.all([
    readInput("template_plan.json").then((response) => response.json()),
    showCaptions ? readInput("captions.ass").then((response) => response.text()) : "",
  ]);
  const segment = plan.segments.find((scene) => scene.id === id);
  if (!segment) throw new Error(`Missing segment ${id} in template plan`);

  const cues = assCues(subtitles);
  if (showCaptions && !cues.length) throw new Error("ASS file contains no dialogue");
  const timelineStartMs = Math.round(segment.timelineStartSec * 1000);
  const { beatMap, duration } = segment;
  const chapters = beatMap.map((beat) => ({
    title: beat.displayLabel,
    start: beat.localStartSec,
    end: beat.localEndSec,
  }));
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

    // Keep the original ASS timecodes when the same cue spans two scenes.
    const timelineMs = timelineStartMs + Math.round(t * 1000);
    const cue = cues.find((entry) => entry.start <= timelineMs && timelineMs < entry.end);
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
