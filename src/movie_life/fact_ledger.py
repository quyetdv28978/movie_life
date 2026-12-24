"""Fact Ledger validator ported from howznguyen/shorts-kit (§9).

Validates `facts.json` and `sources.json` (plus optional cited fact IDs from
a script/narration):
- unique IDs in both files
- required fields present
- every fact source ID exists in `sources.json`
- cited facts are `verified` (or `contested` with a non-empty `caveat`)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any


VALID_STATUSES = frozenset({"verified", "contested", "unverified"})


def _load_list(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path}: expected a JSON array")
    for idx, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"{path}[{idx}]: expected a JSON object")
    return data


def validate_ledger(
    facts: list[dict[str, Any]],
    sources: list[dict[str, Any]],
    cited_fact_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Validate fact and source records, returning `{ok, errors, warnings, stats}`."""
    errors: list[str] = []
    warnings: list[str] = []

    source_by_id: dict[str, dict[str, Any]] = {}
    for idx, src in enumerate(sources):
        sid = str(src.get("id") or "").strip()
        if not sid:
            errors.append(f"sources[{idx}]: missing 'id'")
            continue
        if sid in source_by_id:
            errors.append(f"sources[{idx}]: duplicate source id {sid!r}")
            continue
        for req in ("title", "publisher", "accessed"):
            if not str(src.get(req) or "").strip():
                errors.append(f"source {sid}: missing required field '{req}'")
        licence = str(src.get("licence") or "").strip().lower()
        if not str(src.get("url") or "").strip() and not licence.startswith("own"):
            warnings.append(f"source {sid}: missing 'url' for non-own source")
        if src.get("kind") in {"image", "footage", "music", "sfx", "font"} and not licence:
            warnings.append(f"source {sid}: asset missing 'licence'")
        source_by_id[sid] = src

    fact_by_id: dict[str, dict[str, Any]] = {}
    for idx, fact in enumerate(facts):
        fid = str(fact.get("id") or "").strip()
        if not fid:
            errors.append(f"facts[{idx}]: missing 'id'")
            continue
        if fid in fact_by_id:
            errors.append(f"facts[{idx}]: duplicate fact id {fid!r}")
            continue
        if not str(fact.get("claim") or "").strip():
            errors.append(f"fact {fid}: missing required field 'claim'")
        if not str(fact.get("checkedAt") or "").strip():
            errors.append(f"fact {fid}: missing required field 'checkedAt'")
        status = str(fact.get("status") or "").strip()
        if status not in VALID_STATUSES:
            errors.append(f"fact {fid}: invalid status {status!r}")
        src_ids = fact.get("sources") or []
        if status == "verified" and not src_ids:
            errors.append(f"fact {fid}: verified fact must list at least one source")
        if status == "contested" and not str(fact.get("caveat") or "").strip():
            warnings.append(f"fact {fid}: contested fact has no 'caveat'")
        for sid in src_ids:
            if sid not in source_by_id:
                errors.append(f"fact {fid}: references unknown source {sid!r}")
            elif source_by_id[sid].get("role") == "candidate-finder":
                warnings.append(f"fact {fid}: backed by candidate-finder source {sid!r}")
        fact_by_id[fid] = fact

    for fid in cited_fact_ids or []:
        fact = fact_by_id.get(fid)
        if fact is None:
            errors.append(f"cited fact {fid!r} not found in facts.json")
            continue
        status = str(fact.get("status") or "").strip()
        if status == "unverified":
            errors.append(f"cited fact {fid!r} is unverified")
        elif status == "contested" and not str(fact.get("caveat") or "").strip():
            errors.append(f"cited contested fact {fid!r} is missing required 'caveat'")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "facts": len(facts),
            "sources": len(sources),
            "cited": len(cited_fact_ids or []),
        },
    }


def validate_ledger_files(
    facts_path: Path | str,
    sources_path: Path | str,
    cited_fact_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Load `facts.json` and `sources.json` from disk and validate them."""
    facts = _load_list(Path(facts_path))
    sources = _load_list(Path(sources_path))
    return validate_ledger(facts, sources, cited_fact_ids=cited_fact_ids)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate movie_life Fact Ledger files.")
    parser.add_argument("--facts", required=True, help="Path to facts.json")
    parser.add_argument("--sources", required=True, help="Path to sources.json")
    parser.add_argument("--cite", nargs="*", default=[], help="Fact IDs cited by script")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args(argv)

    result = validate_ledger_files(args.facts, args.sources, cited_fact_ids=args.cite or None)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if result["ok"] else "FAIL"
        print(f"Fact Ledger {status}: {result['stats']['facts']} facts, {result['stats']['sources']} sources")
        for err in result["errors"]:
            print(f"  ERROR: {err}")
        for warn in result["warnings"]:
            print(f"  WARN:  {warn}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
