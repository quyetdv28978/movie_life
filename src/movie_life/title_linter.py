"""YouTube 21-hook classifier & title/thumbnail linter.

Combines Jakeschincariol/youtube-agent-skill (`title.py`, `hookscore.py`,
21 `hooks.json` formulas) with Vietnamese Unicode tokenization and heuristics
from `movie-studio/score.py`. Zero external dependencies.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any


HERE = Path(__file__).resolve().parent
HOOKS_PATH = HERE / "hooks.json"

DESKTOP_LIMIT = 60
MOBILE_LIMIT = 40
HARD_LIMIT = 100

VAGUE_WORDS = frozenset({
    "amazing", "incredible", "insane", "crazy", "huge", "massive", "ultimate",
    "best", "powerful", "secret", "revolutionary", "mindblowing", "epic",
    "perfect", "complete", "everything", "unbelievable",
    # Vietnamese equivalents
    "đỉnh", "siêu", "khủng", "bí", "tuyệt",
})

STOP_WORDS = frozenset({
    "the", "a", "an", "of", "for", "to", "in", "on", "and", "or", "is", "are",
    "with", "your", "you", "my", "i", "this", "that", "it", "how", "what", "why",
    # Vietnamese stopwords
    "vì", "sao", "mà", "lại", "vẫn", "được", "có", "thì", "của", "và", "là",
    "trong", "cho", "với", "những", "các", "một",
})

FILLER_WORDS = frozenset({
    "basically", "actually", "literally", "just", "really", "very", "so",
    "kind", "sort", "like", "guys", "hey", "welcome", "today", "video",
    "subscribe", "channel", "xin", "chào", "hôm", "nay", "đăng", "ký", "kênh",
})

CONCRETE_RE = re.compile(
    r"\b(\d[\d,.]*\s?(%|k|m|x|s|h|giờ|phút|giây|ngày|năm|triệu|tỷ)?|"
    r"\$\d|\d+\s?(second|minute|hour|day|week|month|year)s?)\b",
    re.I,
)
YOU_RE = re.compile(r"\b(you|your|you're|youre|yourself|bạn|bạn có)\b", re.I)
STAKE_RE = re.compile(
    r"\b(lose|lost|wasting|waste|quit|fail|broke|cost|risk|before|stop|never|"
    r"die|dying|dead|nứt|hỏng|vỡ|liệt|mất|chết|thua|lỗ)\b",
    re.I,
)
CURIOSITY_RE = re.compile(
    r"\b(why|how|what|which|until|before|but|nobody|almost|except|reason|"
    r"actually|sao|vì sao|nhưng|lại|vẫn|tại sao)\b",
    re.I,
)

VI_QUESTION_MATCHES = (r"\bsao\b", r"\bvì sao\b", r"\btại sao\b")


def load_hooks(path: Path = HOOKS_PATH) -> list[dict[str, Any]]:
    """Load the 21 hook formulas from `hooks.json` with Vietnamese question additions."""
    data = json.loads(path.read_text(encoding="utf-8"))
    hooks = data["hooks"]
    for item in hooks:
        if item.get("id") == "the-question":
            existing = set(item.get("match", []))
            for pat in VI_QUESTION_MATCHES:
                if pat not in existing:
                    item["match"].append(pat)
    return hooks


def words(text: str) -> list[str]:
    """Unicode-aware word tokenizer supporting both English and Vietnamese."""
    return re.findall(r"\w+", text.lower())


def check_title(title: str, thumb: str | None = None) -> dict[str, Any]:
    """Lint a YouTube title and optional thumbnail text pairing."""
    t = title.strip()
    n = len(t)
    issues: list[tuple[str, str]] = []
    good: list[str] = []

    if n > HARD_LIMIT:
        issues.append(("length", f"{n} characters - YouTube's hard limit is {HARD_LIMIT}"))
    elif n > DESKTOP_LIMIT:
        issues.append(("length", f"{n} characters - desktop search cuts near {DESKTOP_LIMIT}"))
    else:
        good.append(f"{n} characters, inside the {DESKTOP_LIMIT}-character desktop cut")

    if n > MOBILE_LIMIT:
        head = t[:MOBILE_LIMIT].rsplit(" ", 1)[0]
        issues.append(("mobile", f'a mobile feed shows about "{head}..." - check the subject survives'))

    caps = [w for w in t.split() if len(w) > 2 and w.isupper()]
    if len(caps) > 2:
        issues.append(("shouting", f"{len(caps)} all-caps words - two is the ceiling before it reads as spam"))
    elif caps:
        good.append(f"{len(caps)} all-caps word for emphasis")

    vague_hits = [w for w in words(t) if w in VAGUE_WORDS]
    if vague_hits:
        issues.append(("vague", f"{', '.join(sorted(set(vague_hits)))} - swap for a number, a name or a date"))

    nums = re.findall(r"\d[\d,.]*%?", t)
    if nums:
        good.append(f"carries a concrete figure ({', '.join(nums[:3])})")
    else:
        issues.append(("no-number", "no number, date or name - the most reliable single fix"))

    if t.endswith("?"):
        good.append("open question in the title")

    front = [w for w in words(t)[:3] if w not in STOP_WORDS]
    if not front:
        issues.append(("front-load", "the first three words are all filler - move the subject forward"))

    if thumb:
        tw, hw = set(words(t)) - STOP_WORDS, set(words(thumb)) - STOP_WORDS
        shared = tw & hw
        if shared:
            issues.append((
                "duplicate",
                f"thumbnail repeats the title on {', '.join(sorted(shared))} - "
                "the thumbnail should say what the title does not",
            ))
        else:
            good.append("thumbnail and title carry different words")
        if len(words(thumb)) > 4:
            issues.append(("thumb-length", f"{len(words(thumb))} words on the thumbnail - three is the ceiling"))

    score = max(0, min(100, 100 - 14 * len(issues) + 4 * len(good)))
    return {"title": t, "chars": n, "score": score, "issues": issues, "good": good}


def classify_hook(text: str, hooks: list[dict[str, Any]] | None = None) -> tuple[str, int]:
    """Classify a hook against the 21 formulas in `hooks.json`."""
    formulas = hooks if hooks is not None else load_hooks()
    best_name = "Unclassified"
    best_hits = 0
    for formula in formulas:
        hits = sum(1 for pat in formula["match"] if re.search(pat, text, re.I))
        if hits > best_hits:
            best_name = formula["name"]
            best_hits = hits
    return best_name, best_hits


def score_hook(text: str, hooks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Score a spoken hook (0-100) across specificity, address, stakes, curiosity, brevity."""
    toks = words(text)
    if not toks:
        parts = {"SPECIFICITY": 0, "ADDRESS": 0, "STAKES": 0, "CURIOSITY": 0, "BREVITY": 0}
        return {"parts": parts, "verdict": 0, "band": "WEAK", "formula": "Unclassified", "hits": 0}

    nums = len(CONCRETE_RE.findall(text))
    vague_n = sum(1 for w in toks if w in VAGUE_WORDS)
    filler_n = sum(1 for w in toks if w in FILLER_WORDS)
    proper_n = sum(1 for w in text.split()[1:] if w[:1].isupper())
    specificity = max(0, min(100, 34 + nums * 22 - vague_n * 16 - filler_n * 5 + min(18, 6 * proper_n)))

    you_n = len(YOU_RE.findall(text))
    first6 = 30 if YOU_RE.search(" ".join(text.split()[:6])) else 0
    address = max(0, min(100, 26 + you_n * 20 + first6))

    stake_n = len(STAKE_RE.findall(text))
    stakes = max(0, min(100, 22 + stake_n * 26 + (14 if CONCRETE_RE.search(text) else 0)))

    cur_n = len(CURIOSITY_RE.findall(text))
    q_bonus = 18 if text.strip().endswith("?") else 0
    closed_pen = -18 if re.search(r"\b(because|so that|which means|bởi vì)\b", text, re.I) else 0
    curiosity = max(0, min(100, 24 + cur_n * 17 + q_bonus + closed_pen))

    wc = len(toks)
    if 9 <= wc <= 24:
        brevity = 100
    elif wc < 9:
        brevity = max(30, 100 - (9 - wc) * 11)
    else:
        brevity = max(10, 100 - (wc - 24) * 7)

    parts = {
        "SPECIFICITY": specificity,
        "ADDRESS": address,
        "STAKES": stakes,
        "CURIOSITY": curiosity,
        "BREVITY": brevity,
    }
    vals = list(parts.values())
    verdict = round(0.6 * (sum(vals) / len(vals)) + 0.4 * min(vals))
    band = "STRONG" if verdict >= 72 else "WORKABLE" if verdict >= 55 else "WEAK"
    formula, hits = classify_hook(text, hooks=hooks)
    return {"parts": parts, "verdict": verdict, "band": band, "formula": formula, "hits": hits}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lint YouTube hook, title, and thumbnail pairing.")
    parser.add_argument("--hook", help="Spoken hook text")
    parser.add_argument("--title", help="Video title")
    parser.add_argument("--thumb", help="Thumbnail text (optional)")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args(argv)

    if not args.hook and not args.title:
        parser.error("Provide at least --hook or --title")

    out: dict[str, Any] = {}
    if args.hook:
        out["hook"] = score_hook(args.hook)
    if args.title:
        out["package"] = check_title(args.title, args.thumb)

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
