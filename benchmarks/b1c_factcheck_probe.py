#!/usr/bin/env python3
"""B1c Fact-check probe: Wikipedia + Wikidata (primary) + TMDB vi-VN 5-movie check."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from movie_life.factcheck import (  # noqa: E402
    fetch_wikidata_entity,
    fetch_wikipedia_summary,
    probe_tmdb_vi_coverage,
)

FIVE_MOVIES = [
    {"wiki_en": "Inception", "tmdb_id": 27205},
    {"wiki_en": "Parasite_(2019_film)", "tmdb_id": 496243},
    {"wiki_en": "Interstellar_(film)", "tmdb_id": 157336},
    {"wiki_en": "The_Shawshank_Redemption", "tmdb_id": 278},
    {"wiki_en": "Spirited_Away", "tmdb_id": 129},
]


def main() -> None:
    wiki_rows = []
    for item in FIVE_MOVIES:
        summary = fetch_wikipedia_summary(item["wiki_en"], lang="en")
        qid = summary.get("wikibase_item")
        wd = fetch_wikidata_entity(qid) if qid else {}
        wiki_rows.append(
            {
                "wiki_title": summary.get("title"),
                "qid": qid,
                "label_vi": wd.get("label_vi"),
                "desc_vi": wd.get("desc_vi"),
                "imdb_ids": wd.get("imdb_ids"),
                "tmdb_ids": wd.get("tmdb_ids"),
                "extract_len": len(summary.get("extract", "")),
            }
        )

    tmdb_report = probe_tmdb_vi_coverage([m["tmdb_id"] for m in FIVE_MOVIES])
    report = {
        "primary_sources": "Wikipedia + Wikidata",
        "movies_checked": len(wiki_rows),
        "wikipedia_wikidata": wiki_rows,
        "tmdb_vi_probe": tmdb_report,
    }
    out_path = Path(__file__).resolve().parent / "b1c_factcheck_report.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
