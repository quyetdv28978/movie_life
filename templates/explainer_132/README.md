# Explainer 132

This directory contains the style catalog and launcher. The 132 style directories and runtime live in the separate [explainer-video](https://github.com/doorlessai/explainer-video) checkout. On the VPS use the existing checkout alongside movie_life. Run `npm ci` only in a fresh checkout, never over an active worker's dependencies.

```bash
export EXPLAINER_ROOT=/opt/data/workspace/explainer-video
export CHROME_PATH="$(find "$HOME/.cache/ms-playwright" -type f -name chrome-headless-shell -print -quit)"
EXPLAINER_GPU=0 ./scripts/quick-render.sh "$STYLE_ID" /tmp/preview.mp4 9:16
```

Set `STYLE_ID` with a catalog ID. Run one render at a time. CPU previews use SwiftShader. GPU production requires a separate hardware EGL check.
