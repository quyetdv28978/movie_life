"""Vietnamese number-to-words normalization and pre-TTS raw-digit guard."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any
import unicodedata

_DIGITS = ("không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín")
_SCALES = ("", "nghìn", "triệu", "tỷ", "nghìn tỷ")


def _read_three_digits(n: int, full_hundreds: bool) -> str:
    h, rem = divmod(n, 100)
    t, u = divmod(rem, 10)
    parts: list[str] = []

    if h > 0 or full_hundreds:
        parts.append(f"{_DIGITS[h]} trăm")
        if t == 0 and u > 0:
            parts.append("linh")

    if t > 1:
        parts.append(f"{_DIGITS[t]} mươi")
        if u == 1:
            parts.append("mốt")
        elif u == 4:
            parts.append("tư")
        elif u == 5:
            parts.append("lăm")
        elif u > 0:
            parts.append(_DIGITS[u])
    elif t == 1:
        parts.append("mười")
        if u == 5:
            parts.append("lăm")
        elif u > 0:
            parts.append(_DIGITS[u])
    elif u > 0:
        parts.append(_DIGITS[u])

    return " ".join(parts)


def int_to_vi_words(n: int) -> str:
    """Convert an integer to spoken Vietnamese words (e.g. 2019 -> 'hai nghìn không trăm mười chín')."""
    if n < 0:
        return f"âm {int_to_vi_words(-n)}"
    if n == 0:
        return "không"

    groups: list[int] = []
    cur = n
    while cur > 0:
        groups.append(cur % 1000)
        cur //= 1000

    parts: list[str] = []
    for idx in range(len(groups) - 1, -1, -1):
        val = groups[idx]
        if val == 0:
            continue
        # Use full hundreds ('không trăm ...') when there is a higher group before this one
        full_hundreds = idx < len(groups) - 1
        chunk = _read_three_digits(val, full_hundreds=full_hundreds)
        scale = _SCALES[idx] if idx < len(_SCALES) else ""
        parts.append(f"{chunk} {scale}".strip())
    return " ".join(parts)


def _replace_date_dmy(m: re.Match[str]) -> str:
    d, mo, y = int(m.group("d")), int(m.group("m")), int(m.group("y"))
    prefix = "" if m.group("kw") else "ngày "
    return f"{m.group('kw') or ''}{prefix}{int_to_vi_words(d)} tháng {int_to_vi_words(mo)} năm {int_to_vi_words(y)}"


def _replace_date_dm(m: re.Match[str]) -> str:
    d, mo = int(m.group("d")), int(m.group("m"))
    prefix = "" if m.group("kw") else "ngày "
    return f"{m.group('kw') or ''}{prefix}{int_to_vi_words(d)} tháng {int_to_vi_words(mo)}"


def _replace_percent(m: re.Match[str]) -> str:
    raw = m.group(1)
    return f"{_number_token_to_vi(raw)} phần trăm"


def _replace_phone(m: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", m.group(0))
    if digits.startswith("84") and len(digits) == 11:
        digits = "0" + digits[2:]
    if len(digits) in (10, 11) and digits.startswith("0"):
        return " ".join(_DIGITS[int(ch)] for ch in digits)
    return int_to_vi_words(int(digits))


def _replace_time(m: re.Match[str]) -> str:
    h, mm = int(m.group(1)), int(m.group(2))
    return f"{int_to_vi_words(h)} giờ {int_to_vi_words(mm)} phút"


def _replace_money(m: re.Match[str]) -> str:
    text = m.group(0)
    currency = "đồng" if "₫" in text else "đô la"
    num = re.sub(r"[$₫\s]", "", text)
    return f"{_number_token_to_vi(num)} {currency}"


def _number_token_to_vi(token: str) -> str:
    # Handle thousands-grouped integers like 1.000 or 2,500 vs decimals like 3.5 or 3,5
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", token):
        return int_to_vi_words(int(re.sub(r"[.,]", "", token)))
    if "." in token or "," in token:
        sep = "." if "." in token else ","
        whole, frac = token.split(sep, 1)
        if len(frac) > 1 and frac.startswith("0"):
            frac_words = " ".join(_DIGITS[int(ch)] for ch in frac)
        else:
            frac_words = int_to_vi_words(int(frac))
        return f"{int_to_vi_words(int(whole))} phẩy {frac_words}"
    return int_to_vi_words(int(token))


def normalize_vi_numbers(text: str) -> str:
    """Normalize dates, VN phones, times, currencies, percentages, decimals, and integers into Vietnamese words."""
    out = unicodedata.normalize("NFC", text)
    # VN phone numbers (0xxx xxx xxx / +84 xxx xxx xxx)
    out = re.sub(r"(?<!\w)(?:\+84[\s.-]?|0)\d{2,3}[\s.-]?\d{3}[\s.-]?\d{3,4}(?!\w)", _replace_phone, out)
    # Full dates DD/MM/YYYY or DD-MM-YYYY
    out = re.sub(
        r"(?P<kw>ngày\s+)?\b(?P<d>\d{1,2})[/\-](?P<m>\d{1,2})[/\-](?P<y>\d{4})\b",
        _replace_date_dmy,
        out,
        flags=re.IGNORECASE,
    )
    # Day/month DD/MM (only when day 1..31 and month 1..12)
    out = re.sub(
        r"(?P<kw>ngày\s+)?\b(?P<d>[0-2]?\d|3[01])/(?P<m>[0]?\d|1[0-2])\b",
        _replace_date_dm,
        out,
        flags=re.IGNORECASE,
    )
    # Clock times HH:MM
    out = re.sub(r"\b(\d{1,2}):(\d{2})\b", _replace_time, out)
    # Currencies (100.000₫ / $19.99)
    out = re.sub(r"(?:\d[\d.,]*\s*₫|\$\s*\d[\d.,]*)", _replace_money, out)
    # Percentages e.g. 50%, 3.5%
    out = re.sub(r"\b(\d+(?:[.,]\d+)?)\s*%", _replace_percent, out)
    # Remaining standalone numbers (do not touch alphanumeric codes like 'B2' or 'COVID-19')
    out = re.sub(r"(?<![\w-])\d+(?:[.,]\d+)*(?!\w)", lambda m: _number_token_to_vi(m.group(0)), out)
    return re.sub(r"\s{2,}", " ", out).strip()


normalize_numbers = normalize_vi_numbers

DEFAULT_PRONOUNCE_DICT_PATH = Path(__file__).resolve().parents[2] / "assets" / "pronounce_dict.json"
_PRONOUNCE_CACHE: tuple[str, int, dict[str, str]] | None = None


def load_pronounce_dict(dict_path: Path | None = None) -> dict[str, str]:
    """Load pre-TTS pronunciation dictionary (cached by path + mtime_ns)."""
    global _PRONOUNCE_CACHE
    target = Path(dict_path) if dict_path is not None else DEFAULT_PRONOUNCE_DICT_PATH
    if not target.is_file():
        return {}
    st_mtime = target.stat().st_mtime_ns
    key_str = str(target)
    if _PRONOUNCE_CACHE is not None and _PRONOUNCE_CACHE[0] == key_str and _PRONOUNCE_CACHE[1] == st_mtime:
        return dict(_PRONOUNCE_CACHE[2])
    raw = json.loads(target.read_text(encoding="utf-8"))
    mapping = {
        unicodedata.normalize("NFC", str(k).strip()): unicodedata.normalize("NFC", str(v).strip())
        for k, v in (raw.items() if isinstance(raw, dict) else [])
        if str(k).strip() and str(v).strip()
    }
    _PRONOUNCE_CACHE = (key_str, st_mtime, mapping)
    return dict(mapping)


def apply_pronounce_dict(
    text: str,
    mapping: dict[str, str] | None = None,
    glossary: list[dict[str, Any]] | None = None,
) -> str:
    """Replace acronyms & foreign proper names for TTS only, keeping subtitle display text untouched.

    Short ALL-CAPS acronyms (e.g. 'AI', 'VIP', 'WHO') match case-sensitively so lowercase
    Vietnamese words ('ai', 'vip') are never altered; mixed-case proper names match case-insensitively.
    """
    out = unicodedata.normalize("NFC", text)
    merged = load_pronounce_dict() if mapping is None else {
        unicodedata.normalize("NFC", str(k).strip()): unicodedata.normalize("NFC", str(v).strip())
        for k, v in mapping.items()
        if str(k).strip() and str(v).strip()
    }
    if glossary:
        for item in glossary:
            if not isinstance(item, dict):
                continue
            name = unicodedata.normalize("NFC", str(item.get("name") or "").strip())
            spoken = unicodedata.normalize("NFC", str(item.get("tts") or item.get("pronounce") or "").strip())
            if name and spoken:
                merged[name] = spoken
    if not merged:
        return out

    case_exact: dict[str, str] = {}
    case_fold: dict[str, str] = {}
    for k, v in merged.items():
        if k.isupper() and len(re.sub(r"[^A-Za-z]", "", k)) <= 5:
            case_exact[k] = v
        else:
            case_fold[k.lower()] = v

    if case_exact:
        pat_cs = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(k) for k in sorted(case_exact, key=len, reverse=True)) + r")(?!\w)")
        out = pat_cs.sub(lambda m: case_exact[m.group(0)], out)
    if case_fold:
        raw_keys = sorted((k for k in merged if not (k.isupper() and len(re.sub(r"[^A-Za-z]", "", k)) <= 5)), key=len, reverse=True)
        pat_ci = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(k) for k in raw_keys) + r")(?!\w)", flags=re.IGNORECASE)
        out = pat_ci.sub(lambda m: case_fold[m.group(0).lower()], out)
    return out


def normalize_vi_tts(
    text: str,
    mapping: dict[str, str] | None = None,
    glossary: list[dict[str, Any]] | None = None,
) -> str:
    """Full pre-TTS normalization: pronunciation dictionary first, then Vietnamese number-to-words."""
    return normalize_vi_numbers(apply_pronounce_dict(text, mapping=mapping, glossary=glossary))



def assert_no_raw_digits(text: str) -> None:
    """Fail-closed guard before TTS: reject any remaining digits, '%', or '/'."""
    bad = re.findall(r"\d+|%|/", text)
    if bad:
        raise ValueError(f"Unnormalized tokens remain before TTS: {bad[:10]}")


# Atomic Vietnamese compound words / fixed expressions that must never be split across subtitle lines or cues.
VI_COMPOUND_WORDS: tuple[str, ...] = (
    "cành cọ vàng",
    "hộp bánh pizza",
    "đối diện nhau",
    "cơn mưa lớn",
    "mỹ thuật",
    "giáo viên",
    "gia sư",
    "tầng hầm",
    "căn hầm",
    "đồi cao",
    "khoảng cách",
    "con dốc",
    "vực thẳm",
    "bong joon-ho",
    "kể chuyện",
    "nói dối",
    "khéo léo",
    "ban ngày",
    "ban đêm",
    "bánh pizza",
    "kiếm sống",
    "qua ngày",
    "ấp ủ",
    "kế hoạch",
    "đổi đời",
    "thay nhau",
    "chiếm chỗ",
    "người khác",
    "người nghèo",
    "người giàu",
    "anh hùng",
    "kẻ ác",
    "đối diện",
    "cầu thang",
    "cơ thể",
    "cơn mưa",
    "sinh nhật",
    "diễn ra",
    "nắng đẹp",
    "lịch sử",
    "hay nhất",
    "đáp án",
    "đổi chỗ",
    "bộ phim",
    "giàu nghèo",
    "bất kỳ",
    "bình luận",
    "bên dưới",
    "ấn độ dương",
    "thái bình dương",
    "dầu mỏ",
    "đất rộng",
    "đảo quốc",
    "cửa ngõ",
    "eo biển",
    "hàng hải",
    "kho bãi",
    "tài chính",
    "giấy tờ",
    "đúng giờ",
    "tất cả",
    "vị trí",
    "luật lệ",
    "dự đoán",
    "bộ máy",
    "lao động",
    "đào tạo",
    "nước ngọt",
    "quy hoạch",
    "mét vuông",
    "đầu tư",
    "chất xám",
    "tài nguyên",
    "niềm tin",
)
