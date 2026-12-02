#!/usr/bin/env python3
"""Suggest a classification for a paper with a language model.

    python src/classify.py <id>            # suggest for an existing entry (for comparison)
    python src/classify.py --file x.yaml   # suggest for a draft entry

The model sees the title and abstract, the taxonomy, the scope rules, and a
few similar entries that people have already classified. It returns a theme,
sub-themes, type, tags, XR modality, lifecycle phases and a scope verdict,
each backed by a quote from the abstract.

Nothing it says is taken on trust:
  * every label is checked against src/taxonomy.py and dropped if unknown;
  * every quote is checked against the abstract and dropped if not verbatim;
  * the result is a *suggestion* -- the editor shows it for a person to accept,
    edit or reject, and nothing is written without that.
Bibliographic facts are never asked of the model when a registry has them.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from database import load_papers  # noqa: E402
from llm import LLMError, complete_json  # noqa: E402
from taxonomy import (ALL_TAGS, DISPLAY_ONLY_GROUPS, LIFECYCLE_PHASES, MASTER_TAG_ORDER,  # noqa: E402
                      PAPER_TYPES, PRIMARY_CATEGORIES, SUBTHEMES, SUBTHEME_NAMES, TAG_GROUPS,
                      XR_MODALITIES)

ROOT = Path(__file__).resolve().parent.parent
_GROUP_LABEL_OF = {t: label for label, tags in TAG_GROUPS if label not in DISPLAY_ONLY_GROUPS for t in tags}

SCHEMA = {
    "type": "object",
    "properties": {
        "in_scope": {"type": "boolean"},
        "scope_reason": {"type": "string"},
        "primary_category": {"enum": PRIMARY_CATEGORIES},
        "subthemes": {"type": "array", "items": {"enum": SUBTHEME_NAMES}, "minItems": 1, "maxItems": 4},
        "type": {"enum": PAPER_TYPES},
        "tags": {"type": "array", "items": {"enum": MASTER_TAG_ORDER}, "minItems": 1, "maxItems": 14},
        "xr": {"type": "array", "items": {"enum": XR_MODALITIES}},
        "lifecycle": {"type": "array", "items": {"enum": LIFECYCLE_PHASES}},
        "evidence": {
            "type": "array",
            "items": {"type": "object",
                      "properties": {"label": {"type": "string"}, "quote": {"type": "string"}},
                      "required": ["label", "quote"]},
        },
    },
    "required": ["in_scope", "scope_reason", "primary_category", "subthemes", "type", "tags",
                 "xr", "lifecycle", "evidence"],
}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9-]{3,}", text.lower())}


def similar_entries(entry: dict, papers: list[dict], k: int = 4) -> list[dict]:
    """The k classified entries whose title and abstract share the most words."""
    mine = _words(f"{entry.get('title', '')} {entry.get('title', '')} {entry.get('abstract', '')}")
    scored = []
    for p in papers:
        if p.get("id") == entry.get("id") or not p.get("subthemes"):
            continue
        theirs = _words(f"{p.get('title', '')} {p.get('title', '')} {p.get('abstract', '')}")
        if theirs:
            scored.append((len(mine & theirs) / (len(theirs) ** 0.5), p))
    scored.sort(key=lambda s: -s[0])
    return [p for _, p in scored[:k]]


def _prompt(entry: dict, examples: list[dict]) -> tuple[str, str]:
    scope = (ROOT / "SCOPE.md").read_text(encoding="utf-8") if (ROOT / "SCOPE.md").exists() else ""
    subthemes = "\n".join(f"- {s['section']} {s['name']}  (theme: {s['theme']})" for s in SUBTHEMES)
    tag_lines = "\n".join(
        f"- {label}: {', '.join(tags)}" if label in DISPLAY_ONLY_GROUPS
        else f"- [{label}]: {', '.join(tags)}"
        for label, tags in TAG_GROUPS
    )
    system = f"""You classify research papers for XRAI4AEC, a curated database of work on extended reality
(XR) and artificial intelligence (AI) for architecture, engineering and construction, organised by the
themes and sub-themes of a survey paper. Classify from the title and abstract only. Be precise and
conservative: choose labels the abstract clearly supports, not ones it merely mentions.

THEMES (choose exactly one primary_category: the paper's main contribution):
{chr(10).join('- ' + t for t in PRIMARY_CATEGORIES)}

SUB-THEMES (choose the 1-3 the paper substantially addresses; they may lie outside its theme):
{subthemes}

TYPES: research (new method/system/study), review (survey or literature review), dataset (main
contribution is data or a benchmark), tool (software/library), case-study (industry project,
report or real-world deployment).

TAGS (use only these exact strings; a bracketed group name is itself a tag -- include it whenever you
use a tag from that group):
{tag_lines}

XR: which of {', '.join(XR_MODALITIES)} the paper uses; "none" if no XR is involved.
LIFECYCLE: building lifecycle phases addressed: {', '.join(LIFECYCLE_PHASES)}.

EVIDENCE: for theme, each sub-theme and the scope verdict, give the label and a short VERBATIM quote
from the abstract that supports it. Do not paraphrase inside quotes.

SCOPE RULES:
{scope}"""
    # Examples are shown as JSON: some models imitate the examples' format
    # more faithfully than they obey the requested schema.
    shots = "\n\n".join(
        f"Title: {p['title']}\nAbstract: {' '.join(str(p.get('abstract', '')).split())[:700]}\n"
        "Classification: " + json.dumps({k: p.get(k) for k in ("primary_category", "subthemes", "type", "tags")},
                                        ensure_ascii=False)
        for p in examples
    )
    user = (f"Already-classified entries similar to this paper, for calibration:\n\n{shots}\n\n"
            f"---\nClassify this paper.\n\nTitle: {entry.get('title', '')}\n"
            f"Abstract: {' '.join(str(entry.get('abstract', '')).split())}\n\n"
            f"Answer with one JSON object containing: {', '.join(SCHEMA['required'])}.")
    return system, user


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", str(text).lower()).split())


def sanitize(raw: dict, entry: dict) -> dict:
    """Keep only what the taxonomy allows and the abstract supports."""
    # An endpoint that does not enforce the schema can put anything in a list.
    strings = lambda values: [v for v in values if isinstance(v, str)] if isinstance(values, list) else []  # noqa: E731
    pick = lambda values, allowed: [v for v in dict.fromkeys(strings(values)) if v in allowed]  # noqa: E731
    tags = pick(raw.get("tags"), ALL_TAGS)
    # House convention: a tag's group label travels with it.
    for t in list(tags):
        label = _GROUP_LABEL_OF.get(t)
        if label and label not in tags:
            tags.append(label)
    tags = [t for t in MASTER_TAG_ORDER if t in tags]
    subthemes = [s for s in SUBTHEME_NAMES if s in set(strings(raw.get("subthemes")))]
    xr = pick(raw.get("xr"), XR_MODALITIES)
    if len(xr) > 1 and "none" in xr:
        xr.remove("none")
    haystack = _norm(f"{entry.get('title', '')} {entry.get('abstract', '')}")
    given = raw.get("evidence") if isinstance(raw.get("evidence"), list) else []
    evidence = [e for e in given
                if isinstance(e, dict) and len(_norm(e.get("quote", ""))) >= 8
                and _norm(e.get("quote", "")) in haystack]
    category = raw.get("primary_category") if isinstance(raw.get("primary_category"), str) else ""
    kind = raw.get("type") if isinstance(raw.get("type"), str) else ""
    return {
        "in_scope": bool(raw.get("in_scope")),
        "scope_reason": str(raw.get("scope_reason") or "").strip(),
        "primary_category": category if category in PRIMARY_CATEGORIES else "",
        "subthemes": subthemes,
        "type": kind if kind in PAPER_TYPES else "",
        "tags": tags,
        "xr": xr,
        "lifecycle": [p for p in LIFECYCLE_PHASES if p in set(strings(raw.get("lifecycle")))],
        "evidence": evidence,
        "dropped_quotes": len(given) - len(evidence),
    }


def suggest(entry: dict, papers: list[dict] | None = None, model: str | None = None) -> dict:
    if not str(entry.get("abstract") or "").strip():
        raise ValueError("a classification needs at least an abstract")
    papers = load_papers(fill_defaults=False) if papers is None else papers
    system, user = _prompt(entry, similar_entries(entry, papers))
    try:
        raw = complete_json(system, user, SCHEMA, model=model)
    except LLMError as exc:
        if "did not return JSON" not in str(exc):
            raise
        raw = complete_json(system, user + "\n\nReply with JSON only, no other text.", SCHEMA, model=model)
    return sanitize(raw, entry)


def main() -> int:
    import json
    import yaml
    args = sys.argv[1:]
    papers = load_papers(fill_defaults=False)
    if args[:1] == ["--file"]:
        entry = yaml.safe_load(Path(args[1]).read_text(encoding="utf-8"))
    else:
        entry = next((p for p in papers if p["id"] == args[0]), None) if args else None
        if entry is None:
            print(__doc__)
            return 1
    print(json.dumps(suggest(entry, papers), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
