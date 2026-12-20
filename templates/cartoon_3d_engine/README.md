# movie_life — `cartoon_3d_engine` (Three.js + Remotion 2.5D Hybrid · $0 AI Video)

Production 2.5D Hybrid engine for **Làn 1** storytelling channels (2D custom channel-DNA characters inside real PBR Three.js 3D worlds + N8AO + Macro LensBlur + Bloom + real voice-synced lip-sync & Karaoke/2-word Vietnamese captions).

## Channel DNA Map (Mandatory Separation for YPP Safety)
- **`QueVanPhong`** (`src/videos/que_van_phong/`): Bright 3D Modern Office PBR (reusable 100-ep set) + thick-ink lanyard office stickmen (NO paper border) + 2-word lowercase white captions (`24 fps`).
- **`SachVi`** (`src/videos/sach_vi/`): Warm walnut cozy study / bookshelf + brass banker's lamp + warm terracotta-sweater minimalist thinker + physical 3D metaphors (`24 fps`).
- **`NauruDKT`** (`src/videos/nauru_dkt/`): Outdoor Pacific geographic maquette diorama + olive-jacket editorial MC with warm-ivory die-cut paper margin (`24–30 fps`).
- **DO NOT** reuse default repo templates (`court`/`rail`/`diorama` faces or European castle sets) directly in published episodes.

## Anti-Flicker & Speed Rules (Verified 2026-12-19)
1. **ALWAYS render with `concurrency: 1`** on ANGLE-EGL (`scripts/render_movie_life.mjs` locks this). Using `concurrency >= 2` causes cross-tab WebGL texture-unit bleed (blue↔yellow character color flicker) and alternating-frame jitter.
2. **Fast settings:** `24 fps`, `multisampling={0}`, `N8AO halfRes={true} aoSamples={8}`, `shadowMap 1024`, `pixelFormat: "yuv420p"`, and `-c:v copy` muxing with `-af loudnorm=I=-14:TP=-1.5:LRA=11`.
3. **Mandatory Gate:** Every rendered MP4 MUST pass **`[VISUAL_GATE_AGY]`** (human-eye/vision check for flicker, color jumps, clipping, and sync) before publishing.

## Usage
```bash
npm ci
CHROME_PATH="$(find "$HOME/.cache/ms-playwright" -type f -name chrome-headless-shell -print -quit)" REMOTION_GL=angle-egl \
  node scripts/render_movie_life.mjs QueVanPhong path/to/voice.wav out/video.mp4
```

On the CPU-only OVH VPS use `REMOTION_GL=swangle` for local previews only.
SwiftShader does not verify hardware EGL or pass the production GPU gate.
The RailPainted demo is omitted because its narration timestamps are unavailable.
