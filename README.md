# movie_life — MVP Pipeline (Hybrid: Reuse + Thin Layer)

Thin orchestration, fact-check, prompts, channel templates, checklists, and VPS B0b Docker isolation for `movie_life`.

## Architecture Rules
- **B0b VPS Isolation (`infra/vps/`):** On-demand Docker (`docker compose --profile job run --rm`), hard caps `--cpus=2.5 --memory=4g`, `concurrency=1`, `>=14GB` disk guard, auto-cleanup, `rclone` offload. Never install PyTorch/Whisper/ONNX directly on VPS host.
- **AGPL-3.0 Boundary:** `zcbacxc/movie-narrator` is **never forked or copied** into this repo; it is invoked strictly as an external CLI/Docker tool via `src/movie_life/tools/movie_narrator.py`.
- **Copyright Gate:** Original stickman/illustration + licensed stock by default; film footage strictly short clips (<= 3.5s) with transformative commentary.

## Repo Layout
- `infra/vps/`: B0b Docker Compose, `run-job.sh`, `sync-and-clean.sh`
- `src/movie_life/`: Thin orchestrator + SQLite job queue + artifact logger (`orchestrator.py`), Wikipedia/Wikidata/TMDB fact-check (`factcheck.py`), `movie-narrator` CLI wrapper (`tools/movie_narrator.py`)
- `prompts/`: 60s review script prompt & plot fact-check prompt
- `templates/`: Stickman storyboard, `.ass` subtitles, thumbnail spec, audio bed/ducking rules
- `docs/`: Publishing checklist & post-publish retention tracker
- `benchmarks/`: B1 TTS shootout, B1b PhoWhisper STT, B1c fact-check probe, B3 Shorts comparison
- `voices/`: Rendered TTS audio samples for Quyet's listening evaluation
- `tests/`: Stdlib unit tests (`python3.12 -m unittest discover -s tests -v`)
