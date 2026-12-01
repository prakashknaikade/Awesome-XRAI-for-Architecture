#!/usr/bin/env python3
"""JSON Schema for one paper file (data/papers/<id>.yaml).

    python src/schema.py            # (re)write schema/paper.schema.json
    python src/schema.py --check    # fail if the committed schema is out of date

The schema is generated, never edited: the allowed themes and tags come from
src/taxonomy.py and the field list from src/database.py, so it cannot drift
from what the validator enforces. It exists for everything that is not this
repository's own Python -- an editor's YAML plugin, an LLM asked to produce an
entry with structured output, a script in another language. It is also
published with the site, next to papers.json.

It covers what can be said about one file in isolation. Checks that need the
whole database (duplicates, alias clashes) or that are easier to explain in
words (the BibTeX key must equal the id) stay in src/validate_yaml.py.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from database import ARXIV_ID_RE, DOI_RE, FIELD_ORDER, ID_RE, REPO_ROOT, REQUIRED_FIELDS  # noqa: E402
from taxonomy import (LIFECYCLE_PHASES, MASTER_TAG_ORDER, PAPER_TYPES, PRIMARY_CATEGORIES,  # noqa: E402
                      SUBTHEME_NAMES, XR_MODALITIES)

SCHEMA_PATH = REPO_ROOT / "schema" / "paper.schema.json"

_URL = {"type": "string", "pattern": r"^https?://\S+$"}


def build_schema() -> dict:
    properties = {
        "id": {
            "type": "string",
            "pattern": ID_RE.pattern,
            "description": "First author's surname + year + first word of the title, lowercase ASCII "
                           "(e.g. kerbl20233d). Also the file name, the BibTeX key and the page URL.",
        },
        "title": {"type": "string", "minLength": 1},
        "authors": {
            "type": "string",
            "minLength": 1,
            "description": "Comma-separated, each as 'Given Family'.",
        },
        "year": {
            "type": "string",
            "pattern": r"^(19|20)\d{2}$",
            "description": "Publication year, as a quoted string.",
        },
        "publication_date": {"type": "string", "description": "ISO date or datetime, when known."},
        "date_source": {"enum": ["arxiv", "manual", "estimated"]},
        "primary_category": {
            "enum": list(PRIMARY_CATEGORIES),
            "description": "Exactly one of the survey's six themes.",
        },
        "subthemes": {
            "type": "array",
            "minItems": 1,
            "uniqueItems": True,
            "items": {"enum": list(SUBTHEME_NAMES)},
            "description": "The survey's sub-themes (sections 2.1-7.3) the paper speaks to. "
                           "May include sub-themes of other themes.",
        },
        "type": {
            "enum": list(PAPER_TYPES),
            "description": "What kind of work this is. A review of case studies is a review.",
        },
        "tags": {
            "type": "array",
            "minItems": 1,
            "uniqueItems": True,
            "items": {"enum": list(MASTER_TAG_ORDER)},
            "description": "From the taxonomy in src/taxonomy.py.",
        },
        "xr": {
            "type": "array", "uniqueItems": True, "items": {"enum": list(XR_MODALITIES)},
            "description": "XR modalities used; ['none'] when there is no XR. Optional.",
        },
        "lifecycle": {
            "type": "array", "uniqueItems": True, "items": {"enum": list(LIFECYCLE_PHASES)},
            "description": "Building lifecycle phases addressed. Optional.",
        },
        "abstract": {"type": "string", "minLength": 1},
        "paper": {**_URL, "description": "Link to the paper: PDF, publisher page or abstract page."},
        "doi": {
            "type": "string",
            "pattern": DOI_RE.pattern,
            "description": "Bare DOI, without https://doi.org/.",
        },
        "arxiv_id": {
            "type": "string",
            "pattern": ARXIV_ID_RE.pattern,
            "description": "arXiv identifier without a version suffix.",
        },
        "project_page": _URL,
        "code": _URL,
        "video": _URL,
        "thumbnail": {"type": "string", "pattern": r"^assets/thumbnails/\S+$"},
        "added_date": {"type": "string", "description": "When the entry joined the database (ISO datetime)."},
        "in_survey": {
            "type": "boolean",
            "description": "true when the paper is cited in v1 of the survey (Zenodo, May 2026); left out otherwise.",
        },
        "aliases": {
            "type": "array",
            "items": {"type": "string", "pattern": r"^[^\s/\\]+$"},
            "description": "Former ids of this paper. Each gets a redirect to the current page.",
        },
        "bibtex": {
            "type": "string",
            "minLength": 1,
            "description": "One BibTeX entry whose citation key equals the id. "
                           "Filled in by src/bibtex_sync.py; do not write it by hand.",
        },
    }
    assert list(properties) == list(FIELD_ORDER), "schema fields out of step with database.FIELD_ORDER"

    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://prakashknaikade.github.io/Awesome-XRAI-for-Architecture/schema/paper.schema.json",
        "title": "XRAI4AEC paper",
        "description": "One entry of the XRAI4AEC paper database, stored as data/papers/<id>.yaml.",
        "type": "object",
        "additionalProperties": False,
        "required": list(REQUIRED_FIELDS),
        "properties": properties,
    }


def render() -> str:
    return json.dumps(build_schema(), indent=2, ensure_ascii=False) + "\n"


def main() -> int:
    text = render()
    current = SCHEMA_PATH.read_text(encoding="utf-8") if SCHEMA_PATH.exists() else None
    rel = SCHEMA_PATH.relative_to(REPO_ROOT)

    if "--check" in sys.argv:
        if current != text:
            print(f"{rel} is out of date. Run: python src/schema.py")
            return 1
        print(f"{rel} is up to date")
        return 0

    if current == text:
        print(f"{rel} already up to date")
    else:
        SCHEMA_PATH.parent.mkdir(parents=True, exist_ok=True)
        SCHEMA_PATH.write_text(text, encoding="utf-8")
        print(f"wrote {rel}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
