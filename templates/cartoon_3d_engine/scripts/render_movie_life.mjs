#!/usr/bin/env node
/**
 * Production CLI for movie_life Làn 1 (cartoon_3d_engine — Three.js + Remotion, 24fps, concurrency=1).
 * Usage:
 *   node scripts/render_movie_life.mjs <CompositionId> <audio.wav> <out.mp4> [--scale 1] [--gl angle-egl]
 *
 * Enforces anti-flicker concurrency=1, pixelFormat=yuv420p, and -14 LUFS audio mastering.
 */
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { bundle } from "@remotion/bundler";
import { renderMedia, selectComposition } from "@remotion/renderer";

const args = process.argv.slice(2);
const opt = (k, d) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : d; };
const [compId, audioPath, outMp4] = args;
if (!compId || !audioPath || !outMp4) {
  console.error("Usage: node scripts/render_movie_life.mjs <CompositionId> <audio.wav> <out.mp4> [--scale 1] [--gl angle-egl]");
  process.exit(1);
}

const CHROME_CANDIDATES = ["/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/usr/bin/chromium", "/usr/bin/chromium-browser"];
const CHROME = process.env.CHROME_PATH || CHROME_CANDIDATES.find((p) => fs.existsSync(p)) || null;
const GL = opt("--gl", process.env.REMOTION_GL || "angle-egl");
const SCALE = Number(opt("--scale", "1"));
const FFMPEG = fs.existsSync("/usr/local/bin/ffmpeg") ? "/usr/local/bin/ffmpeg"
  : fs.existsSync("/usr/bin/ffmpeg") ? "/usr/bin/ffmpeg"
  : path.resolve("node_modules/@remotion/compositor-linux-x64-gnu/ffmpeg");

const t0 = Date.now();
const serveUrl = await bundle({ entryPoint: path.resolve("src/index.tsx"), publicDir: path.resolve("public") });
const composition = await selectComposition({ serveUrl, id: compId, browserExecutable: CHROME, chromiumOptions: { gl: GL } });

const silent = `/tmp/ml_${compId}_${Date.now()}_silent.mp4`;
await renderMedia({
  composition,
  serveUrl,
  codec: "h264",
  pixelFormat: "yuv420p",
  crf: 20,
  scale: SCALE,
  concurrency: 1, // Anti-flicker lock: prevents cross-tab WebGL texture bleed & jitter on ANGLE-EGL
  outputLocation: silent,
  browserExecutable: CHROME,
  chromiumOptions: { gl: GL },
  timeoutInMilliseconds: 900000,
});

fs.mkdirSync(path.dirname(path.resolve(outMp4)), { recursive: true });
execFileSync(FFMPEG, [
  "-y", "-hide_banner", "-loglevel", "error",
  "-i", silent, "-i", path.resolve(audioPath),
  "-map", "0:v:0", "-map", "1:a:0",
  "-c:v", "copy",
  "-c:a", "aac", "-ar", "48000", "-b:a", "192k",
  "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
  "-movflags", "+faststart", "-shortest",
  path.resolve(outMp4),
]);
fs.rmSync(silent, { force: true });
console.log(`DONE ${outMp4} (${Math.round(fs.statSync(outMp4).size / 1024)} KB) in ${((Date.now() - t0) / 1000).toFixed(1)}s`);
