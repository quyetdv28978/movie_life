"""Post-synthesis ending verification and surgical re-synthesis for chunked output.

Some TTS models (observed extensively on OpenAI's ``gpt-4o-mini-tts``) occasionally omit a short
trailing sentence during synthesis: the audio simply ends early, so duration and clipping checks
pass and the loss is silent. Transcription is the only reliable detection. This module confirms
each chunk's ENDING was actually spoken and re-synthesizes the chunks that lost it.

The method is hardened against transcription noise:

- Each chunk is transcribed in ISOLATION (the chunk files already are the isolation). Whisper on
  a long assembled track randomly skips segments (false "missing"), and matching against a bulk
  transcript lets a dropped tail "match" the same words spoken in another chunk (false "present").
- The check is the last sentence's CONTENT-WORD FRACTION, not exact tokens: a dropped sentence
  leaves ~0% of its content words in the transcript, while a spoken one survives hyphen splits
  ("re-checking" -> "rechecking"), numeral wording ("thirty" -> "30"), and currency words
  ("ten bucks" -> "$10") because those are folded out before comparison.
"""

from __future__ import annotations

import json
import os
import random
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

import httpx

from .fit import fit_segment
from .models import Segment
from .tts.base import TTSBackend

TRANSCRIBE_URL = "https://api.openai.com/v1/audio/transcriptions"
TRANSCRIBE_MODEL = "whisper-1"

TranscribeFn = Callable[[Path], str]
LogFn = Callable[[str], None]

# The drop signal is the last sentence's CONTENT words. Numerals, currency, and stopwords are
# folded out because their wording legitimately differs between authored text and a transcript
# ("thirty" / "30", "ten bucks" / "$10").
_NUMBER_WORDS = frozenset(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty "
    "ninety hundred thousand million billion".split()
)
_STOPWORDS = frozenset(
    "a an the and or but of to in on at it its s t ll re m d ve thats lets dont youre were id "
    "well that this these those so i im you your we us our is are be been was here now then "
    "there what when where who how why as for with from into about will would can could should "
    "just do does did has have had".split()
)
_FILLER = frozenset({"bucks", "dollars", "dollar", "cents", "cent", "percent", "oclock"})

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _normalize(text: str) -> str:
    """Lowercase; separators to spaces; then JOIN hyphens/apostrophes (no space) so
    "re-checking" and "that's" collapse to the single token whisper tends to emit."""
    text = re.sub(r"[^a-z0-9'\- ]+", " ", text.lower())
    text = text.replace("'", "").replace("-", "")
    return re.sub(r"\s+", " ", text).strip()


def _tokens(text: str) -> list[str]:
    return [t for t in _normalize(text).split(" ") if t]


def _content_words(tokens: list[str]) -> list[str]:
    return [
        t for t in tokens
        if t not in _STOPWORDS and t not in _FILLER and t not in _NUMBER_WORDS and not t.isdigit()
    ]


def last_sentence(text: str) -> str:
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
    return sentences[-1] if sentences else text


def ending_signature(text: str) -> list[str]:
    """The content words of `text`'s last sentence — what must appear in the transcript.
    Empty means the ending has nothing verifiable (all numerals/stopwords): don't flag it."""
    return _content_words(_tokens(last_sentence(text)))


def fraction_present(signature: list[str], transcript: str) -> float:
    if not signature:
        return 1.0
    present = set(_content_words(_tokens(transcript)))
    return sum(1 for w in signature if w in present) / len(signature)


def missing_words(signature: list[str], transcript: str) -> list[str]:
    present = set(_content_words(_tokens(transcript)))
    return [w for w in signature if w not in present]


class WhisperTranscriber:
    """Transcribe a wav via OpenAI's transcription API, retrying transient errors.

    The API occasionally returns a transient failure mid-pass (observed live: a 404 after 50
    clean calls, plus the usual 429/5xx), so retry with exponential backoff + jitter. A clear
    auth failure (401/403) won't recover and is raised at once.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str = TRANSCRIBE_MODEL,
        timeout: float = 120.0,
        max_attempts: int = 5,
    ) -> None:
        key = api_key or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("OPENAI_API_KEY is not set (required to verify endings)")
        self.model = model
        self.max_attempts = max_attempts
        self._client = httpx.Client(timeout=timeout, headers={"Authorization": f"Bearer {key}"})

    def __call__(self, wav: Path) -> str:
        last_exc: httpx.HTTPError | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                resp = self._client.post(
                    TRANSCRIBE_URL,
                    data={"model": self.model, "response_format": "text"},
                    files={"file": (wav.name, wav.read_bytes(), "audio/wav")},
                )
                resp.raise_for_status()
                return resp.text
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (401, 403):
                    raise
                last_exc = exc
            except httpx.HTTPError as exc:
                last_exc = exc
            if attempt < self.max_attempts:
                time.sleep(min(8.0, 0.4 * 2 ** (attempt - 1)) + random.random() * 0.25)
        assert last_exc is not None
        raise last_exc


@dataclass
class ChunkFailure:
    """A chunk whose synthesized audio never spoke its last sentence."""

    index: int
    file: str
    text: str
    miss: list[str]
    heard: str


def _verify_pass(
    out_dir: Path,
    chunks: list[dict],
    transcribe: TranscribeFn,
    threshold: float,
    log: LogFn,
) -> tuple[int, list[ChunkFailure]]:
    checked = 0
    failures: list[ChunkFailure] = []
    for ch in chunks:
        signature = ending_signature(ch.get("text") or "")
        if not signature:
            continue
        transcript = transcribe(out_dir / ch["file"])
        checked += 1
        if fraction_present(signature, transcript) < threshold:
            failures.append(ChunkFailure(
                index=ch["index"],
                file=ch["file"],
                text=ch["text"],
                miss=missing_words(signature, transcript),
                heard=" ".join(_tokens(transcript)[-9:]),
            ))
        if checked % 10 == 0:
            log(f"  …{checked}/{len(chunks)}")
    return checked, failures


def _write_verify(
    out_dir: Path,
    checked: int,
    failures: list[ChunkFailure],
    merge_only: set[int] | None,
) -> None:
    """Write verify.json. When `merge_only` is set, only those indexes were (re-)checked: they
    replace their previous entries and every other chunk keeps its prior verdict."""
    path = out_dir / "verify.json"
    failed = [asdict(f) for f in failures]
    if merge_only is not None and path.exists():
        try:
            prev = json.loads(path.read_text()).get("failed") or []
        except (OSError, ValueError):
            prev = []
        failed = [f for f in prev if f.get("index") not in merge_only] + failed
    payload = {"ok": not failed, "checked": checked, "failed": failed}
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))


def _segment_from_entry(entry: dict, ordered: list[dict]) -> Segment:
    """Rebuild a fit-able Segment from a manifest entry; the gap to the next chunk's window is
    recomputed from the manifest so a fitted re-synthesis keeps hybrid-overflow semantics."""
    pos = next(i for i, e in enumerate(ordered) if e["index"] == entry["index"])
    gap = (
        max(0, ordered[pos + 1]["start_ms"] - entry["end_ms"])
        if pos + 1 < len(ordered) else 0
    )
    return Segment(
        text=entry["text"], start_ms=entry["start_ms"], end_ms=entry["end_ms"], gap_after_ms=gap
    )


def verify_and_reroll(
    out_dir: str | Path,
    backend: TTSBackend,
    *,
    voice: str | None = None,
    instructions: str | None = None,
    strategy: str = "hybrid",
    max_speedup: float = 1.15,
    threshold: float = 0.5,
    rounds: int = 3,
    only: list[int] | None = None,
    transcribe: TranscribeFn | None = None,
    log: LogFn = print,
) -> list[ChunkFailure]:
    """Verify every chunk's ending was spoken; re-synthesize the ones that lost it.

    Reads `manifest.json` in `out_dir` (restricted to `only` indexes when given), transcribes
    each chunk, and re-rolls failures with the same backend/voice/instructions — overwriting the
    chunk wav and updating the manifest's `audio_ms` — then re-verifies just those, for up to
    `rounds` rounds. Raw chunks re-synthesize naturally; fitted chunks re-fit to their manifest
    window. Writes `verify.json` ({ok, checked, failed}) after every pass. Returns the chunks
    still failing — the drop is stochastic, so a chunk that survives `rounds` re-rolls needs its
    TEXT re-authored (fold the short trailing sentence into the prior one).
    """
    out_dir = Path(out_dir)
    manifest_path = out_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    entries: list[dict] = manifest.get("chunks") or []
    ordered = sorted(entries, key=lambda e: e["index"])
    targets = ordered if only is None else [e for e in ordered if e["index"] in set(only)]
    if not targets:
        raise ValueError("no chunks to verify" + (" (--only matched none)" if only else ""))
    if transcribe is None:
        transcribe = WhisperTranscriber()
    fitted = (manifest.get("chunk_audio") or "fitted") == "fitted"

    log(f"verifying endings on {len(targets)} chunk(s)…")
    checked, failures = _verify_pass(out_dir, targets, transcribe, threshold, log)
    _write_verify(out_dir, checked, failures, set(only) if only is not None else None)

    for _ in range(rounds):
        if not failures:
            break
        recheck: list[dict] = []
        for f in failures:
            log(f'  re-rolling chunk {f.index}: …"{last_sentence(f.text)}"')
            entry = next(e for e in ordered if e["index"] == f.index)
            if fitted:
                audio = fit_segment(
                    backend, _segment_from_entry(entry, ordered),
                    voice=voice, strategy=strategy, max_speedup=max_speedup,
                    instructions=instructions,
                )
            else:
                audio = backend.synthesize(entry["text"], voice=voice, instructions=instructions)
            audio.export(out_dir / entry["file"], format="wav")
            entry["audio_ms"] = len(audio)
            recheck.append(entry)
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
        checked, failures = _verify_pass(out_dir, recheck, transcribe, threshold, log)
        _write_verify(out_dir, checked, failures, {e["index"] for e in recheck})
    return failures
