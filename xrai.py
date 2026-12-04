#!/usr/bin/env python3
"""Command-line access to the XRAI4AEC paper database.

    python xrai.py search "floor plan diffusion" [--theme T] [--subtheme S] [--tag T] [--type T] [--year Y]
    python xrai.py show <id>                    # one entry as YAML (former ids work too)
    python xrai.py check-duplicate <doi | arXiv id | URL | "title">
    python xrai.py taxonomy                     # themes, sub-themes, types, tags
    python xrai.py add <arXiv id/URL | DOI/DOI URL>   # draft data/papers/<id>.yaml
    python xrai.py check <file.yaml>            # validate one proposed entry, write nothing
    python xrai.py review [origin/main] [--suggest]   # triage the entries a branch/PR changes
    python xrai.py suggest <id | file.yaml>     # classification suggestion from the configured LLM
    python xrai.py discover "<request>" [--subtheme S] [--from D] [--max N]   # new candidates from the indexes
    python xrai.py queue <folder> [<folder>=borderline ...]   # candidate files into the editor's Bulk smart import
    python xrai.py validate                     # the checks CI runs, whole database
    python xrai.py build [--serve]              # resolve citations, validate, build _site/

Add --json to search, show, check-duplicate, taxonomy and check for
machine-readable output. Everything here is read-only except `add` (which only
creates a new file) and `build`. `discover` searches arXiv, Crossref and OpenAlex
and asks the model to screen what it finds; it writes nothing.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

import yaml  # noqa: E402

from database import DATA_DIR, dump_entry, load_papers, paper_path, write_paper  # noqa: E402
import query  # noqa: E402


def emit(data, as_json: bool, text: str) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False) if as_json else text)


def cmd_search(a) -> int:
    rows = query.search(" ".join(a.words), theme=a.theme, subtheme=a.subtheme, tag=a.tag,
                        paper_type=a.type, year=a.year, limit=a.limit)
    text = "\n".join(f"{r['id']:34s} {r['year']}  {r['title'][:80]}" for r in rows) or "no matches"
    emit(rows, a.json, text)
    return 0


def cmd_show(a) -> int:
    entry = query.get_paper(a.id)
    if not entry:
        print(f"no paper with id or former id '{a.id}'", file=sys.stderr)
        return 1
    emit(entry, a.json, dump_entry(entry).rstrip())
    return 0


def cmd_check_duplicate(a) -> int:
    value = a.value.strip()
    kwargs = {}
    if value.startswith("http"):
        kwargs["url"] = value
    elif value.startswith("10."):
        kwargs["doi"] = value
    elif query.ARXIV_IN_TEXT.fullmatch(value):
        kwargs["arxiv_id"] = value
    else:
        kwargs["title"] = value
    found = query.find_duplicates(**kwargs)
    text = "\n".join(f"{d['id']}: {d['title'][:80]}  ({', '.join(d['reasons'])})" for d in found) \
        or "not in the database"
    emit(found, a.json, text)
    return 0 if not found else 3   # 3: already present, so scripts can branch on it


def cmd_taxonomy(a) -> int:
    t = query.taxonomy()
    lines = ["THEMES"] + [f"  {x}" for x in t["themes"]]
    lines += ["", "SUB-THEMES"] + [f"  {s['section']}  {s['name']}" for s in t["subthemes"]]
    lines += ["", "TYPES", "  " + ", ".join(t["types"]), "", "TAGS (by group)"]
    for g in t["tag_groups"]:
        lines.append(f"  {g['group']}" + ("" if g["group_is_a_tag"] else "  (heading only)"))
        lines.append("      " + "; ".join(g["tags"]))
    emit(t, a.json, "\n".join(lines))
    return 0


def cmd_add(a) -> int:
    from metadata import MetadataError, draft_entry
    papers = load_papers(fill_defaults=False)
    sources: dict = {}
    try:
        entry = draft_entry(a.source, taken={p["id"] for p in papers}, sources=sources)
    except MetadataError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"facts from {sources.get('facts', 'the registry')}; "
          + (f"abstract from {sources['abstract']}" if sources.get("abstract")
             else "no abstract in any registry: copy it from the paper (see CONTRIBUTING.md for API keys)"),
          file=sys.stderr)
    dupes = query.find_duplicates(title=entry["title"], doi=entry.get("doi", ""),
                                  arxiv_id=entry.get("arxiv_id", ""), papers=papers)
    if dupes:
        print(f"already in the database as {dupes[0]['id']} ({', '.join(dupes[0]['reasons'])}); nothing written")
        return 3
    path = paper_path(entry["id"])
    if a.dry_run:
        print(dump_entry(entry).rstrip())
        return 0
    write_paper(entry)
    print(f"wrote {path.relative_to(ROOT)}\n")
    print("Facts come from the registry. Now fill in the classification:")
    print("  primary_category  one theme      (python xrai.py taxonomy)")
    print("  subthemes         one or more    (may lie outside the theme)")
    print("  tags              one or more, from src/taxonomy.py")
    print("  type              research | review | dataset | tool | case-study")
    print("Check it against SCOPE.md, then:  python xrai.py build")
    return 0


def cmd_check(a) -> int:
    entry = yaml.safe_load(Path(a.file).read_text(encoding="utf-8"))
    if not isinstance(entry, dict):
        print("error: the file must hold one paper (a mapping)", file=sys.stderr)
        return 1
    result = query.check_entry(entry)
    if a.json:
        print(json.dumps({k: v for k, v in result.items() if k != "yaml"}, indent=2, ensure_ascii=False))
    else:
        for e in result["errors"]:
            print(f"error:   {e}")
        for w in result["warnings"]:
            print(f"warning: {w}")
        print("valid" if result["valid"] else "not valid")
    return 0 if result["valid"] else 1


def cmd_suggest(a) -> int:
    from classify import suggest
    from llm import LLMError
    papers = load_papers(fill_defaults=False)
    entry = query.get_paper(a.target, papers)
    if entry is None and Path(a.target).is_file():
        entry = yaml.safe_load(Path(a.target).read_text(encoding="utf-8"))
    if not entry:
        print(f"no paper or file '{a.target}'", file=sys.stderr)
        return 1
    try:
        print(json.dumps(suggest(entry, papers), indent=2, ensure_ascii=False))
    except (LLMError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_review(a) -> int:
    """For each entry the branch adds or changes: checks, and optionally a second opinion."""
    from validate_yaml import changed_ids
    papers = load_papers(fill_defaults=False)
    ids = sorted(changed_ids(a.base, DATA_DIR))
    if not ids:
        print(f"no paper files changed relative to {a.base}")
        return 0
    print(f"{len(ids)} entr{'y' if len(ids) == 1 else 'ies'} changed relative to {a.base}\n")
    worst = 0
    for pid in ids:
        entry = query.get_paper(pid, papers)
        if entry is None:
            print(f"{pid}: deleted\n")
            continue
        result = query.check_entry(entry, papers)
        verdict = "ok" if result["valid"] else "BLOCKING"
        worst = max(worst, 0 if result["valid"] else 1)
        print(f"{pid}  [{verdict}]  {entry.get('title', '')[:70]}")
        print(f"   {entry.get('primary_category')} | {', '.join(entry.get('subthemes') or [])} | {entry.get('type')}")
        for e in result["errors"]:
            print(f"   error:   {e}")
        for w in result["warnings"]:
            print(f"   warning: {w}")
        if a.suggest and entry.get("abstract"):
            from classify import suggest
            from llm import LLMError
            try:
                s = suggest(entry, [p for p in papers if p["id"] != pid])
            except LLMError as exc:
                print(f"   (no model opinion: {exc})")
            else:
                if not s["in_scope"]:
                    print(f"   model: OUT OF SCOPE? {s['scope_reason'][:160]}")
                for field in ("primary_category", "subthemes", "type"):
                    if s[field] and s[field] != entry.get(field):
                        print(f"   model would choose {field}: {s[field]}")
                extra = sorted(set(s["tags"]) - set(entry.get("tags") or []))
                if extra:
                    print(f"   model would add tags: {extra}")
        print()
    print("Facts (title, authors, year, links) still need checking against the source: see the review-paper-pr skill.")
    return worst


def run(*cmd) -> int:
    return subprocess.run([sys.executable, *cmd], cwd=ROOT).returncode


def main() -> int:
    ap = argparse.ArgumentParser(prog="xrai", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search", help="find papers")
    s.add_argument("words", nargs="*")
    s.add_argument("--theme"); s.add_argument("--subtheme"); s.add_argument("--tag")
    s.add_argument("--type"); s.add_argument("--year")
    s.add_argument("--limit", type=int, default=20)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_search)

    s = sub.add_parser("show", help="one paper as YAML")
    s.add_argument("id"); s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("check-duplicate", help="is this paper already in? (exit 3 if so)")
    s.add_argument("value"); s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_check_duplicate)

    s = sub.add_parser("taxonomy", help="themes, sub-themes, types and tags")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_taxonomy)

    s = sub.add_parser("add", help="draft a new entry from an arXiv id or a DOI")
    s.add_argument("source"); s.add_argument("--dry-run", action="store_true", help="print, do not write")
    s.set_defaults(func=cmd_add)

    s = sub.add_parser("check", help="validate one proposed entry file, write nothing")
    s.add_argument("file"); s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_check)

    s = sub.add_parser("review", help="triage the entries changed relative to a base ref")
    s.add_argument("base", nargs="?", default="origin/main")
    s.add_argument("--suggest", action="store_true", help="also ask the configured LLM for a second opinion")
    s.set_defaults(func=cmd_review)

    s = sub.add_parser("suggest", help="classification suggestion for an entry or a draft file")
    s.add_argument("target")
    s.set_defaults(func=cmd_suggest)

    s = sub.add_parser("discover", add_help=False,
                       help="find new papers for a request in words (see: xrai.py discover --help)")
    s.set_defaults(func=None)

    s = sub.add_parser("queue", add_help=False,
                       help="put a folder of candidate files into the editor's Bulk smart import (see: xrai.py queue --help)")
    s.set_defaults(func=None)

    s = sub.add_parser("validate", help="the checks CI runs")
    s.set_defaults(func=lambda a: run("build.py", "--check"))

    s = sub.add_parser("build", help="resolve citations, validate, build _site/")
    s.add_argument("--serve", action="store_true"); s.add_argument("--offline", action="store_true")
    s.set_defaults(func=lambda a: run("build.py", *(["--serve"] if a.serve else []),
                                      *(["--offline"] if a.offline else [])))

    if sys.argv[1:2] == ["discover"]:
        # Its options are bulk_import's own; hand the rest of the line over as it is.
        from bulk_import import main as discover
        return discover(sys.argv[2:], prog="xrai.py discover")
    if sys.argv[1:2] == ["queue"]:
        from bulk_import import queue_main
        return queue_main(sys.argv[2:], prog="xrai.py queue")
    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
