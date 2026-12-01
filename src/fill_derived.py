#!/usr/bin/env python3
"""Fill in `subthemes` and `type` for entries that do not have them yet.

    python src/fill_derived.py            # fill gaps, write the changed files
    python src/fill_derived.py --dry-run  # report only

Both are derived from the entry's tags (see derive_subthemes / derive_type in
src/taxonomy.py). Only missing values are filled: a value someone set by hand
is never overwritten, so the derivation is a starting point, not the final say.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from database import load_papers, write_paper  # noqa: E402
from taxonomy import derive_subthemes, derive_type  # noqa: E402


def fill(entry: dict) -> list[str]:
    """Fill the gaps in one entry, in place. Returns the fields it set."""
    filled = []
    if not entry.get("subthemes"):
        subthemes = derive_subthemes(entry.get("tags"), entry.get("primary_category"))
        if subthemes:
            entry["subthemes"] = subthemes
            filled.append("subthemes")
    if not entry.get("type"):
        entry["type"] = derive_type(entry.get("tags"))
        filled.append("type")
    return filled


def main() -> int:
    dry = "--dry-run" in sys.argv
    papers = load_papers(fill_defaults=False)
    changed = 0
    for entry in papers:
        fields = fill(entry)
        if fields:
            changed += 1
            print(f"  {entry['id']}: {', '.join(fields)}")
            if not dry:
                write_paper(entry)
    verb = "would fill" if dry else "filled"
    print(f"{verb} {changed} entr{'y' if changed == 1 else 'ies'}" if changed else "nothing to fill")
    return 0


if __name__ == "__main__":
    sys.exit(main())
