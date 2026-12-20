import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { bundle } from "@remotion/bundler";
import { renderMedia, selectComposition } from "@remotion/renderer";

const CHROME = process.env.CHROME_PATH || "/usr/bin/google-chrome";
const GL = process.env.REMOTION_GL || "angle-egl";
const OUT_DIR = path.resolve("../compare_3ways");
const SAMPLE_DIR = path.resolve("../compare_3ways/channel_samples");
const FFMPEG = path.resolve("node_modules/@remotion/compositor-linux-x64-gnu/ffmpeg");

const JOBS = [
  {
    id: "QueVanPhong",
    audio: path.join(SAMPLE_DIR, "que_van_phong_cuoc_hop_short_01_tiendat.wav"),
    out: path.join(OUT_DIR, "qvp_cuoc_hop_26s.mp4"),
  },
  {
    id: "SachVi",
    audio: path.join(SAMPLE_DIR, "sach_vi_80_20_short_01_huu_dat.wav"),
    out: path.join(OUT_DIR, "sach_vi_80_20_31s.mp4"),
  },
];

const t0 = Date.now();
console.log(`Bundling channels (gl=${GL})...`);
const serveUrl = await bundle({
  entryPoint: path.resolve("src/index.tsx"),
  publicDir: path.resolve("public"),
});
console.log(`Bundled in ${((Date.now() - t0) / 1000).toFixed(1)}s`);

for (const job of JOBS) {
  const jt0 = Date.now();
  console.log(`\n=== Rendering ${job.id} ===`);
  const composition = await selectComposition({
    serveUrl,
    id: job.id,
    browserExecutable: CHROME,
    chromiumOptions: { gl: GL },
  });
  const silent = `/tmp/${job.id}_silent.mp4`;
  let lastPct = -1;
  await renderMedia({
    composition,
    serveUrl,
    codec: "h264",
    pixelFormat: "yuv420p",
    crf: 20,
    scale: 1,
    concurrency: 1, // Single WebGL context prevents ANGLE-EGL cross-tab texture flicker & jitter
    outputLocation: silent,
    browserExecutable: CHROME,
    chromiumOptions: { gl: GL },
    timeoutInMilliseconds: 600000,
    onProgress: ({ progress }) => {
      const pct = Math.floor(progress * 5) * 20;
      if (pct !== lastPct) {
        lastPct = pct;
        console.log(`  [${job.id}] ${Math.round(progress * 100)}% (${((Date.now() - jt0) / 1000).toFixed(1)}s)`);
      }
    },
  });

  const renderSec = ((Date.now() - jt0) / 1000).toFixed(1);
  const mt0 = Date.now();
  // FAST -c:v copy muxing (~2s instead of 51s re-encode!)
  execFileSync(FFMPEG, [
    "-y",
    "-hide_banner",
    "-loglevel", "error",
    "-i", silent,
    "-i", job.audio,
    "-map", "0:v:0",
    "-map", "1:a:0",
    "-c:v", "copy",
    "-c:a", "aac",
    "-ar", "48000",
    "-b:a", "192k",
    "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
    "-movflags", "+faststart",
    "-shortest",
    job.out,
  ]);
  const muxSec = ((Date.now() - mt0) / 1000).toFixed(1);
  const kb = Math.round(fs.statSync(job.out).size / 1024);
  console.log(`DONE ${path.basename(job.out)}: ${kb} KB (render=${renderSec}s, mux=${muxSec}s)`);
}
