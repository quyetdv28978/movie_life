"""Command-line interface."""

from __future__ import annotations

import tempfile
from pathlib import Path

import httpx
import typer
from rich.console import Console
from rich.progress import Progress

from . import __version__
from .assemble import Rendered, assemble
from .chunks import export_chunks, update_chunks
from .mux import mux as mux_audio
from .pipeline import render_segments, render_selected
from .probe import media_duration_ms
from .tts import BACKENDS, get_backend
from .verify import WhisperTranscriber, last_sentence, verify_and_reroll

CHUNK_BY = ("segment", "cue")
CHUNK_AUDIO = ("fitted", "raw")

app = typer.Typer(
    add_completion=False,
    help="Synthesize a timestamp-synced speech track from subtitles and mux it into video.",
)
console = Console()


def _format_duration(ms: int) -> str:
    seconds = ms / 1000
    return f"{int(seconds // 60)}m {seconds % 60:.1f}s"


def _print_cost_recap(engine) -> None:
    report = engine.cost_report()
    if report is None:
        return
    cost = f"~${report.estimated_usd:.3f}" if report.estimated_usd is not None else "n/a"
    console.print(
        f"[bold]Cost[/] ({report.backend} · {report.model})\n"
        f"  segments synthesized   {report.calls}\n"
        f"  characters             {report.characters:,}\n"
        f"  audio generated        {_format_duration(report.audio_ms)}\n"
        f"  estimated cost         {cost}\n"
        f"[dim]{report.note}[/]"
    )


def _build_backend(name: str, voice: str | None, piper_url: str | None, speed: float | None):
    extra: dict[str, object] = {}
    if name == "piper" and piper_url:
        extra["base_url"] = piper_url
    if speed is not None:
        extra["speed"] = speed
    return get_backend(name, voice=voice, **extra)


def _render_segments(
    srt: Path,
    engine,
    *,
    voice: str | None,
    strategy: str,
    max_speedup: float,
    merge_threshold: int,
    mode: str,
    instructions: str | None,
    chunk_by: str = "segment",
    chunk_audio: str = "fitted",
) -> Rendered:
    with Progress(console=console, transient=True) as progress:
        task = progress.add_task("Synthesizing", total=None)

        def on_progress(done: int, total: int) -> None:
            progress.update(task, completed=done, total=total)

        return render_segments(
            srt, engine,
            mode=mode, strategy=strategy, max_speedup=max_speedup,
            merge_threshold_ms=merge_threshold, voice=voice,
            instructions=instructions, chunk_by=chunk_by, chunk_audio=chunk_audio,
            progress=on_progress,
        )


def _render_track(
    srt: Path,
    output: Path,
    *,
    video: Path | None,
    backend: str,
    voice: str | None,
    strategy: str,
    max_speedup: float,
    merge_threshold: int,
    mode: str,
    instructions: str | None,
    piper_url: str | None,
    speed: float | None,
) -> Path:
    try:
        engine = _build_backend(backend, voice, piper_url, speed)
    except (ValueError, RuntimeError) as exc:
        raise typer.BadParameter(str(exc)) from exc

    total_ms = media_duration_ms(video) if video else None
    rendered = _render_segments(
        srt, engine, voice=voice, strategy=strategy, max_speedup=max_speedup,
        merge_threshold=merge_threshold, mode=mode, instructions=instructions,
    )
    track = assemble(rendered, total_ms=total_ms, sample_rate=engine.sample_rate)

    fmt = output.suffix.lstrip(".") or "wav"
    track.export(output, format=fmt)
    console.print(f"[green]Wrote[/] {output} ({len(track) / 1000:.1f}s)")
    _print_cost_recap(engine)
    return output


def _parse_only(only: str | None) -> list[int] | None:
    if only is None:
        return None
    try:
        indexes = sorted({int(part) for part in only.split(",") if part.strip()})
    except ValueError as exc:
        raise typer.BadParameter(
            "--only takes comma-separated chunk indexes, e.g. --only 3,17"
        ) from exc
    if not indexes:
        raise typer.BadParameter("--only is empty")
    return indexes


def _verify_endings(
    out_dir: Path,
    engine,
    *,
    voice: str | None,
    instructions: str | None,
    strategy: str,
    max_speedup: float,
    threshold: float,
    rounds: int,
    only: list[int] | None,
) -> None:
    try:
        transcriber = WhisperTranscriber()
    except RuntimeError as exc:
        raise typer.BadParameter(f"--verify-endings: {exc}") from exc
    try:
        failures = verify_and_reroll(
            out_dir, engine,
            voice=voice, instructions=instructions, strategy=strategy,
            max_speedup=max_speedup, threshold=threshold, rounds=rounds, only=only,
            transcribe=transcriber, log=lambda m: console.print(m, markup=False),
        )
    except httpx.HTTPError as exc:
        console.print(f"[red]Could not verify[/] ({exc}) — do not ship unverified chunks.")
        raise typer.Exit(2) from exc
    if failures:
        console.print(
            f"[red]{len(failures)} chunk(s) still lose their ending after {rounds} re-roll "
            "round(s)[/] — the model drops short trailing sentences; re-author each cue "
            "(fold the tail into the prior sentence), then re-run with --only:"
        )
        for f in failures:
            console.print(
                f'  chunk {f.index} — never spoke "{last_sentence(f.text)}"'
                f" (missing: {', '.join(f.miss)}) | heard …\"{f.heard}\"",
                markup=False,
            )
        raise typer.Exit(1)
    console.print("[green]Verified[/] every chunk's ending was spoken.")


def _render_chunks(
    srt: Path,
    out_dir: Path,
    *,
    backend: str,
    voice: str | None,
    strategy: str,
    max_speedup: float,
    merge_threshold: int,
    mode: str,
    instructions: str | None,
    piper_url: str | None,
    speed: float | None,
    chunk_by: str,
    chunk_audio: str,
    only: list[int] | None = None,
    verify: bool = False,
    verify_thresh: float = 0.5,
    verify_rounds: int = 3,
) -> None:
    if chunk_by not in CHUNK_BY:
        raise typer.BadParameter(f"--chunk-by must be one of: {', '.join(CHUNK_BY)}")
    if chunk_audio not in CHUNK_AUDIO:
        raise typer.BadParameter(f"--chunk-audio must be one of: {', '.join(CHUNK_AUDIO)}")
    try:
        engine = _build_backend(backend, voice, piper_url, speed)
    except (ValueError, RuntimeError) as exc:
        raise typer.BadParameter(str(exc)) from exc

    if only is not None:
        if not (out_dir / "manifest.json").exists():
            raise typer.BadParameter(
                "--only re-synthesizes into an existing --chunks dir; run a full pass first"
            )
        try:
            rendered = render_selected(
                srt, engine, indexes=only,
                mode=mode, strategy=strategy, max_speedup=max_speedup,
                merge_threshold_ms=merge_threshold, voice=voice, instructions=instructions,
                chunk_by=chunk_by, chunk_audio=chunk_audio,
            )
            update_chunks(rendered, out_dir)
        except ValueError as exc:
            raise typer.BadParameter(str(exc)) from exc
        console.print(f"[green]Re-synthesized[/] {len(rendered)} chunk(s) in {out_dir}")
    else:
        rendered_all = _render_segments(
            srt, engine, voice=voice, strategy=strategy, max_speedup=max_speedup,
            merge_threshold=merge_threshold, mode=mode, instructions=instructions,
            chunk_by=chunk_by, chunk_audio=chunk_audio,
        )
        export_chunks(
            rendered_all, out_dir,
            backend_name=engine.name, voice=voice, chunk_by=chunk_by, chunk_audio=chunk_audio,
        )
        console.print(f"[green]Wrote[/] {len(rendered_all)} chunks to {out_dir}")

    try:
        if verify:
            _verify_endings(
                out_dir, engine,
                voice=voice, instructions=instructions, strategy=strategy,
                max_speedup=max_speedup, threshold=verify_thresh, rounds=verify_rounds,
                only=only,
            )
    finally:
        _print_cost_recap(engine)


@app.command()
def generate(
    srt: Path = typer.Argument(..., exists=True, dir_okay=False, help="Subtitle file"),
    output: Path = typer.Option(Path("out.wav"), "-o", "--output", help="Output audio file"),
    video: Path | None = typer.Option(None, "--video", help="Match this media's duration"),
    backend: str = typer.Option("piper", "--backend", help=f"One of: {', '.join(BACKENDS)}"),
    voice: str | None = typer.Option(None, "--voice"),
    strategy: str = typer.Option("hybrid", "--strategy", help="hybrid | overflow | precise"),
    max_speedup: float = typer.Option(1.15, "--max-speedup", help="Cap on speech speed-up"),
    merge_threshold: int = typer.Option(250, "--merge-threshold", help="Cue merge gap (ms)"),
    mode: str = typer.Option("all", "--mode", help="all | descriptive | dialogue"),
    instructions: str | None = typer.Option(
        None, "--instructions", help="Delivery hint (openai instructions, gemini style)"
    ),
    speed: float | None = typer.Option(None, "--speed", help="Base rate (piper default 1.2)"),
    piper_url: str | None = typer.Option(None, "--piper-url", help="gopipertts base URL"),
    chunks: Path | None = typer.Option(
        None, "--chunks", help="Write one file per chunk into this dir (+ manifest.json)"
    ),
    chunk_by: str = typer.Option("segment", "--chunk-by", help=f"One of: {', '.join(CHUNK_BY)}"),
    chunk_audio: str = typer.Option(
        "fitted", "--chunk-audio", help=f"One of: {', '.join(CHUNK_AUDIO)}"
    ),
    only: str | None = typer.Option(
        None, "--only",
        help="Re-synthesize only these chunk indexes (comma-separated) into an existing "
             "--chunks dir, updating its manifest",
    ),
    verify_endings: bool = typer.Option(
        False, "--verify-endings",
        help="Transcribe each chunk and re-synthesize any whose last sentence was dropped "
             "by the TTS model (needs OPENAI_API_KEY; --chunks mode only)",
    ),
    verify_thresh: float = typer.Option(
        0.5, "--verify-thresh",
        help="Fraction of the last sentence's content words that must be heard",
    ),
    verify_rounds: int = typer.Option(
        3, "--verify-rounds", help="Re-roll rounds before giving up on a dropped ending"
    ),
) -> None:
    """Generate a synced speech track from a subtitle file."""
    if chunks is None and (only is not None or verify_endings):
        raise typer.BadParameter("--only and --verify-endings require --chunks")
    if chunks is not None:
        _render_chunks(
            srt, chunks, backend=backend, voice=voice, strategy=strategy,
            max_speedup=max_speedup, merge_threshold=merge_threshold, mode=mode,
            instructions=instructions, piper_url=piper_url, speed=speed,
            chunk_by=chunk_by, chunk_audio=chunk_audio,
            only=_parse_only(only), verify=verify_endings,
            verify_thresh=verify_thresh, verify_rounds=verify_rounds,
        )
        return
    _render_track(
        srt, output, video=video, backend=backend, voice=voice, strategy=strategy,
        max_speedup=max_speedup, merge_threshold=merge_threshold, mode=mode,
        instructions=instructions, piper_url=piper_url, speed=speed,
    )


@app.command()
def mux(
    video: Path = typer.Argument(..., exists=True, dir_okay=False),
    audio: Path = typer.Argument(..., exists=True, dir_okay=False),
    output: Path = typer.Option(..., "-o", "--output"),
    mode: str = typer.Option("replace", "--mode", help="replace | mix"),
) -> None:
    """Mux an audio track into a video."""
    mux_audio(video, audio, output, mode=mode)
    console.print(f"[green]Wrote[/] {output}")


@app.command()
def run(
    video: Path = typer.Argument(..., exists=True, dir_okay=False),
    srt: Path = typer.Argument(..., exists=True, dir_okay=False),
    output: Path = typer.Option(..., "-o", "--output", help="Output video file"),
    backend: str = typer.Option("piper", "--backend", help=f"One of: {', '.join(BACKENDS)}"),
    voice: str | None = typer.Option(None, "--voice"),
    strategy: str = typer.Option("hybrid", "--strategy", help="hybrid | overflow | precise"),
    max_speedup: float = typer.Option(1.15, "--max-speedup"),
    merge_threshold: int = typer.Option(250, "--merge-threshold"),
    mode: str = typer.Option("all", "--mode", help="all | descriptive | dialogue"),
    instructions: str | None = typer.Option(None, "--instructions"),
    speed: float | None = typer.Option(None, "--speed", help="Base rate (piper default 1.2)"),
    mux_mode: str = typer.Option("replace", "--mux-mode", help="replace | mix"),
    piper_url: str | None = typer.Option(None, "--piper-url"),
) -> None:
    """Generate the track and mux it into the video in one step."""
    with tempfile.TemporaryDirectory() as tmp:
        track = Path(tmp) / "track.wav"
        _render_track(
            srt, track, video=video, backend=backend, voice=voice, strategy=strategy,
            max_speedup=max_speedup, merge_threshold=merge_threshold, mode=mode,
            instructions=instructions, piper_url=piper_url, speed=speed,
        )
        mux_audio(video, track, output, mode=mux_mode)
    console.print(f"[green]Wrote[/] {output}")


@app.command()
def voices(
    backend: str = typer.Option("piper", "--backend", help=f"One of: {', '.join(BACKENDS)}"),
    piper_url: str | None = typer.Option(None, "--piper-url"),
) -> None:
    """List available voices for a backend."""
    try:
        engine = _build_backend(backend, None, piper_url, None)
        for v in engine.list_voices():
            console.print(v)
    except (ValueError, RuntimeError) as exc:
        raise typer.BadParameter(str(exc)) from exc


def main() -> None:
    Console(stderr=True).print(f"srt2speech {__version__}", style="dim")
    app()


if __name__ == "__main__":
    main()
