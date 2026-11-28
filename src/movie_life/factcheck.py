"""B1c fact-check helpers: Wikipedia + Wikidata (primary) and TMDB vi-VN coverage probe."""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from typing import Any

USER_AGENT = "movie_life-mvp/0.1 (factcheck; https://github.com/quyetdv28978/movie_life)"


def _get_json(url: str, headers: dict[str, str] | None = None, timeout: int = 15) -> dict[str, Any]:
    req_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_wikipedia_summary(title: str, lang: str = "en") -> dict[str, Any]:
    """Fetch page summary + wikibase_item QID from Wikipedia REST API."""
    encoded = urllib.parse.quote(title.replace(" ", "_"), safe="")
    url = f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{encoded}"
    data = _get_json(url)
    return {
        "lang": lang,
        "title": data.get("title"),
        "description": data.get("description"),
        "extract": data.get("extract", ""),
        "wikibase_item": data.get("wikibase_item"),
        "url": data.get("content_urls", {}).get("desktop", {}).get("page"),
    }


def fetch_wikidata_entity(qid: str) -> dict[str, Any]:
    """Fetch labels (vi, en), descriptions, and key film claims from Wikidata."""
    url = f"https://www.wikidata.org/wiki/Special:EntityData/{urllib.parse.quote(qid)}.json"
    data = _get_json(url)
    entity = data.get("entities", {}).get(qid, {})
    labels = entity.get("labels", {})
    descs = entity.get("descriptions", {})
    claims = entity.get("claims", {})

    def _claim_str(prop: str) -> list[str]:
        out: list[str] = []
        for stmt in claims.get(prop, []):
            val = stmt.get("mainsnak", {}).get("datavalue", {}).get("value")
            if isinstance(val, dict):
                if "time" in val:
                    out.append(val["time"])
                elif "id" in val:
                    out.append(val["id"])
            elif isinstance(val, str):
                out.append(val)
        return out

    return {
        "qid": qid,
        "label_vi": labels.get("vi", {}).get("value"),
        "label_en": labels.get("en", {}).get("value"),
        "desc_vi": descs.get("vi", {}).get("value"),
        "desc_en": descs.get("en", {}).get("value"),
        "imdb_ids": _claim_str("P345"),
        "tmdb_ids": _claim_str("P4947"),
        "publication_dates": _claim_str("P577")[:3],
    }


def probe_tmdb_vi_coverage(
    tmdb_ids: list[int],
    api_key: str | None = None,
    min_vi_ratio: float = 0.8,
) -> dict[str, Any]:
    """Check /3/movie/{id}?language=vi-VN for given TMDB IDs.

    Rule (B1c): if fewer than 4/5 (80%) have a non-empty Vietnamese overview,
    default strategy becomes 'en-US + LLM translate/summarize'.
    """
    key = api_key or os.environ.get("TMDB_API_KEY", "").strip()
    if not key:
        return {
            "status": "blocked_missing_key",
            "message": "TMDB_API_KEY is not set; cannot call /3/movie/{id}?language=vi-VN.",
            "checked": 0,
            "vi_non_empty": 0,
            "recommended_strategy": "en-US + LLM translate/summarize (until TMDB_API_KEY verified)",
        }

    items: list[dict[str, Any]] = []
    vi_non_empty = 0
    for mid in tmdb_ids:
        url = (
            f"https://api.themoviedb.org/3/movie/{mid}"
            f"?language=vi-VN&api_key={urllib.parse.quote(key)}"
        )
        data = _get_json(url)
        overview = (data.get("overview") or "").strip()
        has_vi = bool(overview)
        if has_vi:
            vi_non_empty += 1
        items.append(
            {
                "tmdb_id": mid,
                "title": data.get("title"),
                "has_vi_overview": has_vi,
                "overview_len": len(overview),
            }
        )

    return evaluate_tmdb_coverage(items, min_vi_ratio=min_vi_ratio)


def evaluate_tmdb_coverage(
    items: list[dict[str, Any]], min_vi_ratio: float = 0.8
) -> dict[str, Any]:
    """Pure decision helper for B1c (< 4/5 non-empty vi overview -> fallback to en-US)."""
    total = len(items)
    vi_non_empty = sum(1 for item in items if item.get("has_vi_overview"))
    ratio = (vi_non_empty / total) if total else 0.0
    use_vi = total > 0 and ratio >= min_vi_ratio
    return {
        "status": "ok",
        "checked": total,
        "vi_non_empty": vi_non_empty,
        "ratio": round(ratio, 3),
        "recommended_strategy": (
            "vi-VN direct" if use_vi else "en-US + LLM translate/summarize"
        ),
        "items": items,
    }
