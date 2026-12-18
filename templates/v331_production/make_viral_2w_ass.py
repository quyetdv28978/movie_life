#!/usr/bin/env python3
"""Split CĐ3 .ass subtitles into viral 2-3 word outlined cues (M-20 v3.29) and optionally update template_plan SHA."""
import argparse, hashlib, json, pathlib, re


def parse_ts(ts: str) -> float:
    h, m, s = ts.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def fmt_ts(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def split_chunks(words, max_words=3, max_chars=22):
    chunks, cur = [], []
    for w in words:
        cand = cur + [w]
        if cur and (len(cand) > max_words or len(" ".join(cand)) > max_chars):
            chunks.append(" ".join(cur))
            cur = [w]
        else:
            cur = cand
    if cur:
        chunks.append(" ".join(cur))
    return chunks


def convert_ass(src_text: str, font_size: int = 80, margin_v: int = 330, max_words: int = 3, max_chars: int = 22) -> str:
    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        "PlayResX: 1080\n"
        "PlayResY: 1920\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,DejaVu Sans,{font_size},&H00FFFFFF,&H0000FFFF,&H00141414,&H90000000,"
        f"-1,0,0,0,100,100,0,0,1,7,3,2,50,50,{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events = []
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
        chunks = split_chunks(words, max_words=max_words, max_chars=max_chars)
        total_len = sum(max(1, len(c)) for c in chunks)
        cur_t = t0
        for idx, ch in enumerate(chunks):
            dur = (t1 - t0) * (max(1, len(ch)) / total_len)
            nxt_t = t1 if idx == len(chunks) - 1 else min(t1, cur_t + dur)
            if nxt_t - cur_t < 0.12 and idx < len(chunks) - 1:
                nxt_t = min(t1, cur_t + 0.12)
            events.append(f"Dialogue: 0,{fmt_ts(cur_t)},{fmt_ts(nxt_t)},Default,,0,0,0,,{ch}")
            cur_t = nxt_t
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


def main():
    ap = argparse.ArgumentParser(description="Convert CĐ3 ASS to viral 2-3 word ASS (M-20 v3.29)")
    ap.add_argument("--in-ass", required=True, help="Input CĐ3 .ass file")
    ap.add_argument("--out-ass", required=True, help="Output 2-3 word .ass file")
    ap.add_argument("--plan-json", help="Optional template_plan.json to sync captionsAss & ASS SHA-256")
    ap.add_argument("--font-size", type=int, default=80)
    ap.add_argument("--margin-v", type=int, default=330)
    ap.add_argument("--max-words", type=int, default=3)
    ap.add_argument("--max-chars", type=int, default=22)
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
    )
    out_p.write_text(out_text, encoding="utf-8")
    new_sha = hashlib.sha256(out_p.read_bytes()).hexdigest()
    print(f"WROTE {out_p} (sha256={new_sha})")

    if args.plan_json:
        plan_p = pathlib.Path(args.plan_json)
        plan = json.loads(plan_p.read_text(encoding="utf-8"))
        update_sha_recursive(plan, new_sha, str(out_p))
        plan_p.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"UPDATED plan ASS SHA -> {plan_p}")


if __name__ == "__main__":
    main()
