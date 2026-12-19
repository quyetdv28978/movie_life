import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { bundle } from "@remotion/bundler";
import { renderMedia, renderStill, selectComposition } from "@remotion/renderer";

const CHROME = process.env.CHROME_PATH || "/usr/bin/google-chrome";
const GL = process.env.REMOTION_GL || "angle-egl";
const OUT_DIR = path.resolve("../compare_3ways");
const AUDIO = path.resolve("../compare_3ways/nauru_voice.wav");
const FFMPEG = path.resolve("node_modules/@remotion/compositor-linux-x64-gnu/ffmpeg");

const mode = process.argv[2] || "full";
const t0 = Date.now();
console.log(`Bundling NauruDKT (mode=${mode}, gl=${GL})...`);
const serveUrl = await bundle({
  entryPoint: path.resolve("src/index.tsx"),
  publicDir: path.resolve("public"),
});
const composition = await selectComposition({
  serveUrl,
  id: "NauruDKT",
  browserExecutable: CHROME,
  chromiumOptions: { gl: GL },
});

if (mode === "stills") {
  for (const [idx, fr] of [45, 170, 280, 400, 520, 660].entries()) {
    const p = `/tmp/nauru_dkt_s0${idx + 1}.jpg`;
    await renderStill({
      composition,
      serveUrl,
      frame: fr,
      imageFormat: "jpeg",
      jpegQuality: 88,
      output: p,
      browserExecutable: CHROME,
      chromiumOptions: { gl: GL },
    });
    console.log(`STILL ${p} (frame ${fr})`);
  }
  process.exit(0);
}

const silentMp4 = "/tmp/nauru_dkt_silent.mp4";
const finalMp4 = path.join(OUT_DIR, "nauru_dkt_full_24s.mp4");
let lastPct = -1;
await renderMedia({
  composition,
  serveUrl,
  codec: "h264",
  crf: 19,
  scale: 1,
  concurrency: 1, // Single WebGL context prevents ANGLE-EGL cross-tab texture flicker & jitter
  outputLocation: silentMp4,
  browserExecutable: CHROME,
  chromiumOptions: { gl: GL },
  timeoutInMilliseconds: 600000,
  onProgress: ({ progress }) => {
    const pct = Math.floor(progress * 10) * 10;
    if (pct !== lastPct) {
      lastPct = pct;
      console.log(`  [NauruDKT] ${Math.round(progress * 100)}% (${((Date.now() - t0) / 1000).toFixed(1)}s)`);
    }
  },
});

console.log("Muxing ZeroTTS audio + TV-range yuv420p + -14 LUFS loudness...");
execFileSync(FFMPEG, [
  "-y",
  "-hide_banner",
  "-loglevel", "error",
  "-i", silentMp4,
  "-i", AUDIO,
  "-map", "0:v:0",
  "-map", "1:a:0",
  "-c:v", "libx264",
  "-preset", "fast",
  "-crf", "19",
  "-pix_fmt", "yuv420p",
  "-color_range", "tv",
  "-colorspace", "bt709",
  "-c:a", "aac",
  "-ar", "48000",
  "-b:a", "192k",
  "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
  "-movflags", "+faststart",
  "-shortest",
  finalMp4,
]);
const kb = Math.round(fs.statSync(finalMp4).size / 1024);
console.log(`DONE ${finalMp4}: ${kb} KB in ${((Date.now() - t0) / 1000).toFixed(1)}s`);
