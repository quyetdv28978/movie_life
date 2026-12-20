import fs from "node:fs";
import path from "node:path";
import { bundle } from "@remotion/bundler";
import { renderMedia, selectComposition } from "@remotion/renderer";

const CHROME = process.env.CHROME_PATH || "/usr/bin/google-chrome";
const GL = process.env.REMOTION_GL || "angle-egl";
const OUT_DIR = path.resolve("../compare_3ways");
fs.mkdirSync(OUT_DIR, { recursive: true });

const targets = process.argv.slice(2);
const JOBS = [
  { id: "Diorama", out: "demo_skill_diorama.mp4", range: [0, 119] },
  { id: "CourtPBR", out: "demo_skill_court_pbr.mp4", range: [0, 119] },
].filter((j) => targets.length === 0 || targets.includes(j.id));

const t0 = Date.now();
console.log(`Bundling src/index.tsx (chrome=${CHROME}, gl=${GL})...`);
const serveUrl = await bundle({
  entryPoint: path.resolve("src/index.tsx"),
  publicDir: path.resolve("public"),
});
console.log(`Bundled in ${((Date.now() - t0) / 1000).toFixed(1)}s`);

for (const job of JOBS) {
  const jt0 = Date.now();
  console.log(`\n=== Rendering ${job.id} -> ${job.out} ===`);
  const composition = await selectComposition({
    serveUrl,
    id: job.id,
    browserExecutable: CHROME,
    chromiumOptions: { gl: GL },
  });
  let lastPct = -1;
  const outPath = path.join(OUT_DIR, job.out);
  await renderMedia({
    composition,
    serveUrl,
    codec: "h264",
    crf: 19,
    scale: 1,
    concurrency: 1,
    frameRange: job.range,
    outputLocation: outPath,
    browserExecutable: CHROME,
    chromiumOptions: { gl: GL },
    timeoutInMilliseconds: 300000,
    onProgress: ({ progress }) => {
      const pct = Math.floor(progress * 5) * 20;
      if (pct !== lastPct) {
        lastPct = pct;
        console.log(`  [${job.id}] ${Math.round(progress * 100)}% (${((Date.now() - jt0) / 1000).toFixed(1)}s)`);
      }
    },
  });
  const kb = Math.round(fs.statSync(outPath).size / 1024);
  console.log(`DONE ${job.out}: ${kb} KB in ${((Date.now() - jt0) / 1000).toFixed(1)}s`);
}
