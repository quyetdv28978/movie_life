#!/usr/bin/env python3
"""Split CĐ3 .ass subtitles into viral 2-3 word outlined cues (M-20 v3.29) and optionally update template_plan SHA."""
import argparse, hashlib, json, math, os, pathlib, re, tempfile

_MIN_CUE_SEC = 0.78
_MAX_CPS = 20.5
_MAX_SHIFT_CS = 75
_CJK_CHAR_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")


def parse_ts(ts: str) -> float:
    h, m, s = ts.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def fmt_ts(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def split_chunks_balanced(words: list[str], max_words: int = 3, max_chars: int = 22) -> list[str]:
    """Split words into balanced 2-3 word cues without leaving 1-word orphans when avoidable."""
    n = len(words)
    if n == 0:
        return []
    if n <= max_words and len(" ".join(words)) <= max_chars:
        return [" ".join(words)]
    inf = 10**9
    dp: list[tuple[float, int]] = [(inf, -1)] * (n + 1)
    dp[0] = (0.0, -1)
    for i in range(1, n + 1):
        for k in range(1, min(max_words, i) + 1):
            piece = " ".join(words[i - k : i])
            if k > 1 and len(piece) > max_chars:
                continue
            cost = 100.0 if k == 1 else (1.0 if k == 3 else 2.2)
            if i < n and words[i - 1][-1] in ",.;:!?…":
                cost -= 0.15
            cand = dp[i - k][0] + cost
            if cand < dp[i][0]:
                dp[i] = (cand, i - k)
    chunks: list[str] = []
    cur = n
    while cur > 0:
        prev = dp[cur][1]
        if prev < 0:
            prev = cur - 1
        chunks.append(" ".join(words[prev:cur]))
        cur = prev
    chunks.reverse()
    return chunks


def _min_cue_cs(plain: str) -> int:
    """Minimum centiseconds so check_ass_reading_speed reports 0 fast-flashing cues."""
    req = max(_MIN_CUE_SEC, len(plain) / _MAX_CPS + 0.02)
    if len(plain) >= 18:
        clean = re.sub(r"\s+", "", plain)
        cjk_count = len(_CJK_CHAR_RE.findall(clean))
        other_count = max(0, len(clean) - cjk_count)
        formula_sec = max(0.75, cjk_count / 4.5 + other_count / 15.0 + 0.45)
        req = max(req, formula_sec + 0.03)
    return math.ceil(req * 100 - 1e-9)


def _enforce_min_cue_durations(
    cues: list[dict], max_shift_cs: int = _MAX_SHIFT_CS
) -> list[dict]:
    """Redistribute cue durations within +/- max_shift_cs so no cue flashes too fast."""
    if not cues:
        return []
    orig = [(c["start_cs"], c["end_cs"]) for c in cues]
    times = [[c["start_cs"], c["end_cs"]] for c in cues]
    needed = [_min_cue_cs(c["text"]) for c in cues]

    # Pass 1: expand into adjacent inter-cue gaps without overlapping neighbors
    for i in range(len(times)):
        miss = max(0, needed[i] - (times[i][1] - times[i][0]))
        if miss <= 0:
            continue
        lower = times[i - 1][1] if i > 0 else 0
        upper = times[i + 1][0] if i + 1 < len(times) else times[i][1]
        early = min(max_shift_cs - (orig[i][0] - times[i][0]), miss, max(0, times[i][0] - lower))
        if early > 0:
            times[i][0] -= early
        miss = max(0, needed[i] - (times[i][1] - times[i][0]))
        late = min(max_shift_cs - (times[i][1] - orig[i][1]), miss, max(0, upper - times[i][1]))
        if late > 0:
            times[i][1] += late

    # Pass 2: borrow surplus duration from neighboring longer cues via bounded ripple shifts
    order = sorted(range(len(times)), key=lambda i: (times[i][1] - times[i][0]) - needed[i])
    for i in order:
        need = needed[i] - (times[i][1] - times[i][0])
        if need <= 0:
            continue
        for j in range(i - 1, -1, -1):
            if need <= 0:
                break
            surp_j = (times[j][1] - times[j][0]) - needed[j]
            gap_after_j = times[j + 1][0] - times[j][1]
            avail = max(0, surp_j) + max(0, gap_after_j)
            if avail <= 0:
                continue
            room = avail
            for k in range(j + 1, i + 1):
                room = min(room, times[k][0] - (orig[k][0] - max_shift_cs))
                if k > j + 1:
                    room = min(room, times[k - 1][1] - (orig[k - 1][1] - max_shift_cs))
                elif gap_after_j == 0:
                    room = min(room, times[j][1] - (orig[j][1] - max_shift_cs))
            take = min(need, room)
            if take > 0:
                times[i][0] -= take
                for k in range(i - 1, j, -1):
                    times[k][0] -= take
                    times[k][1] -= take
                if gap_after_j < take:
                    times[j][1] -= take - gap_after_j
                need -= take
        for j in range(i + 1, len(times)):
            if need <= 0:
                break
            surp_j = (times[j][1] - times[j][0]) - needed[j]
            gap_before_j = times[j][0] - times[j - 1][1]
            avail = max(0, surp_j) + max(0, gap_before_j)
            if avail <= 0:
                continue
            room = avail
            for k in range(i, j):
                room = min(room, (orig[k][1] + max_shift_cs) - times[k][1])
                if k + 1 < j:
                    room = min(room, (orig[k + 1][0] + max_shift_cs) - times[k + 1][0])
                elif gap_before_j == 0:
                    room = min(room, (orig[j][0] + max_shift_cs) - times[j][0])
            take = min(need, room)
            if take > 0:
                times[i][1] += take
                for k in range(i + 1, j):
                    times[k][0] += take
                    times[k][1] += take
                if gap_before_j < take:
                    times[j][0] += take - gap_before_j
                need -= take

    out = [
        {"start_cs": s, "end_cs": e, "text": c["text"]}
        for c, (s, e) in zip(cues, times)
    ]

    # Fallback pass: if a cue still falls below minimum duration, merge with shorter adjacent cue
    idx = 0
    while idx < len(out):
        dur_cs = out[idx]["end_cs"] - out[idx]["start_cs"]
        if dur_cs < _min_cue_cs(out[idx]["text"]):
            best_pair = None
            for first in (idx - 1, idx):
                if not 0 <= first < len(out) - 1:
                    continue
                left, right = out[first], out[first + 1]
                merged_txt = f"{left['text']} {right['text']}"
                if len(merged_txt.split()) <= 4 and len(merged_txt) <= 26:
                    best_pair = (
                        len(merged_txt.split()),
                        first,
                        {"start_cs": left["start_cs"], "end_cs": right["end_cs"], "text": merged_txt},
                    )
                    break
            if best_pair is not None:
                _, first, merged = best_pair
                out[first : first + 2] = [merged]
                idx = max(0, first)
                continue
        idx += 1
    return out


def convert_ass(
    src_text: str,
    font_size: int = 80,
    margin_v: int = 330,
    max_words: int = 3,
    max_chars: int = 22,
    style_name: str = "ViralSub",
) -> str:
    header = (
        "[Script Info]\n"
        "Title: Viral 2-3 Word Subtitles\n"
        "ScriptType: v4.00+\n"
        "PlayResX: 1080\n"
        "PlayResY: 1920\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: {style_name},DejaVu Sans,{font_size},&H00FFFFFF,&H0000FFFF,&H00141414,&H90000000,"
        f"-1,0,0,0,100,100,0,0,1,7,3,2,80,80,{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    raw_cues = []
    for line in src_text.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        parts = line.split(",", 9)
        if len(parts) < 10:
            continue
        t0, t1 = parse_ts(parts[1].strip()), parse_ts(parts[2].strip())
        if t1 <= t0:
            continue
        clean = re.sub(r"\{[^}]*\}", "", parts[9]).replace("\\N", " ").strip()
        words = [w for w in clean.split() if w]
        if not words:
            continue
        chunks = split_chunks_balanced(words, max_words=max_words, max_chars=max_chars)
        total_len = sum(max(1, len(c)) for c in chunks)
        cur_t = t0
        for idx, ch in enumerate(chunks):
            dur = (t1 - t0) * (max(1, len(ch)) / total_len)
            nxt_t = t1 if idx == len(chunks) - 1 else min(t1, cur_t + dur)
            raw_cues.append({
                "start_cs": round(cur_t * 100),
                "end_cs": round(nxt_t * 100),
                "text": ch,
            })
            cur_t = nxt_t

    adjusted = _enforce_min_cue_durations(raw_cues)
    events = [
        f"Dialogue: 0,{fmt_ts(c['start_cs'] / 100.0)},{fmt_ts(c['end_cs'] / 100.0)},{style_name},,0,0,0,,{c['text']}"
        for c in adjusted
    ]
    return header + "\n".join(events) + "\n"


def update_sha_recursive(obj, new_sha: str, out_ass_path: str):
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            kl = k.lower()
            if isinstance(v, str) and "ass" in kl and "sha" in kl:
                obj[k] = new_sha
            elif k == "captionsAss" and isinstance(v, str):
                obj[k] = out_ass_path
            else:
                update_sha_recursive(v, new_sha, out_ass_path)
    elif isinstance(obj, list):
        for item in obj:
            update_sha_recursive(item, new_sha, out_ass_path)


def _write_text_atomic(path: pathlib.Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tf:
        tmp = pathlib.Path(tf.name)
        try:
            tf.write(content)
            tf.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def main():
    ap = argparse.ArgumentParser(description="Convert CĐ3 ASS to viral 2-3 word ASS (M-20 v3.29)")
    ap.add_argument("--in-ass", required=True, help="Input CĐ3 .ass file")
    ap.add_argument("--out-ass", required=True, help="Output 2-3 word .ass file")
    ap.add_argument("--plan-json", help="Optional template_plan.json to sync captionsAss & ASS SHA-256")
    ap.add_argument("--font-size", type=int, default=80)
    ap.add_argument("--margin-v", type=int, default=330)
    ap.add_argument("--max-words", type=int, default=3)
    ap.add_argument("--max-chars", type=int, default=22)
    ap.add_argument("--style-name", default="ViralSub")
    args = ap.parse_args()

    in_p = pathlib.Path(args.in_ass)
    out_p = pathlib.Path(args.out_ass)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    out_text = convert_ass(
        in_p.read_text(encoding="utf-8"),
        font_size=args.font_size,
        margin_v=args.margin_v,
        max_words=args.max_words,
        max_chars=args.max_chars,
        style_name=args.style_name,
    )
    _write_text_atomic(out_p, out_text)
    new_sha = hashlib.sha256(out_p.read_bytes()).hexdigest()
    print(f"WROTE {out_p} (sha256={new_sha})")

    if args.plan_json:
        plan_p = pathlib.Path(args.plan_json)
        plan = json.loads(plan_p.read_text(encoding="utf-8"))
        rel_ass = os.path.relpath(out_p.resolve(), plan_p.resolve().parent).replace(os.sep, "/")
        update_sha_recursive(plan, new_sha, rel_ass)
        _write_text_atomic(plan_p, json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
        print(f"UPDATED plan ASS SHA -> {plan_p} (captionsAss={rel_ass})")


if __name__ == "__main__":
    main()
