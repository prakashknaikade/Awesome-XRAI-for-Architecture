#!/usr/bin/env python3
"""Populate the `bibtex` field of every paper in the YAML database.

Resolution cascade, most trustworthy source first:

  1. main.bib, matched by citation key
  2. main.bib, matched by exact normalized title
  3. main.bib, matched by fuzzy title (>= FUZZY_THRESHOLD, reported for review)
  4. arXiv API, for entries whose paper URL is an arXiv link
  5. DOI content negotiation, for entries with a resolvable DOI
  6. A generated @misc entry from the YAML fields

Step 6 always succeeds, so every paper ends up with an entry and
validate_yaml.py can require the field. Every generated key is rewritten to the
paper's YAML id, which keeps keys stable, unique, and aligned with the anchors
and per-paper page URLs used by the site.

Usage:
    python src/bibtex_sync.py                    # fill only missing entries
    python src/bibtex_sync.py --refresh          # re-resolve everything
    python src/bibtex_sync.py --check            # report gaps, write nothing
    python src/bibtex_sync.py --offline          # skip network lookups
"""
from __future__ import annotations

import argparse
import difflib
import re
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_YAML = REPO_ROOT / "awesome_xrai_architecture_papers.yaml"
DEFAULT_BIB = REPO_ROOT / "main.bib"

FUZZY_THRESHOLD = 0.90
CROSSREF_MAILTO = "indianajonestweets@gmail.com"

ARXIV_RE = re.compile(r'arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5})(?:v\d+)?', re.I)
DOI_RE = re.compile(r'\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)')
# Publisher URLs that embed a DOI suffix rather than the DOI itself.
NATURE_RE = re.compile(r'nature\.com/articles/([a-z0-9\-]+)', re.I)
MDPI_RE = re.compile(r'mdpi\.com/(\d{4}-\d{3}[\dxX])/(\d+)/(\d+)/(\d+)', re.I)


# --------------------------------------------------------------------------
# normalization helpers
# --------------------------------------------------------------------------

def norm_title(text: Any) -> str:
    """Lowercase, strip punctuation and collapse whitespace for title matching."""
    return ' '.join(re.sub(r'[^a-z0-9 ]', ' ', str(text or '').lower()).split())


def strip_braces(text: str) -> str:
    return ' '.join(re.sub(r'[{}\\]', '', text).split())


def latex_escape(text: str) -> str:
    """Escape the characters that would break a BibTeX field value."""
    out = str(text or '')
    for char in ('\\', '{', '}', '&', '%', '$', '#', '_'):
        out = out.replace(char, '\\' + char)
    return out


# --------------------------------------------------------------------------
# main.bib
# --------------------------------------------------------------------------

def load_bib_entries(bib_path: Path) -> list[dict]:
    """Parse main.bib into raw entry dicts, preserving the original source text."""
    import bibtexparser
    from bibtexparser.bparser import BibTexParser

    text = bib_path.read_text(encoding='utf-8', errors='replace')
    parser = BibTexParser(common_strings=True)
    parser.ignore_nonstandard_types = False
    parser.homogenize_fields = False
    db = bibtexparser.loads(text, parser=parser)

    # Map each key back to its verbatim block so we re-emit the author's own
    # formatting rather than a round-tripped approximation.
    blocks: dict[str, str] = {}
    starts = [(m.start(), m.group(1).strip()) for m in
              re.finditer(r'@\w+\s*\{\s*([^,]+),', text)]
    for idx, (pos, key) in enumerate(starts):
        end = starts[idx + 1][0] if idx + 1 < len(starts) else len(text)
        blocks[key] = text[pos:end].rstrip().rstrip(',\n \t')

    entries = []
    for entry in db.entries:
        key = entry.get('ID', '')
        entries.append({
            'key': key,
            'title_norm': norm_title(strip_braces(entry.get('title', ''))),
            'doi': (entry.get('doi') or '').strip().lower(),
            'raw': blocks.get(key, ''),
        })
    return entries


def rekey(raw_entry: str, new_key: str) -> str:
    """Rewrite an entry's citation key, leaving the rest of the block untouched.

    Trailing whitespace is stripped per line: YAML cannot store a literal block
    whose lines end in a space, and several upstream sources (arXiv especially)
    emit `title={...}, ` with one.
    """
    entry = re.sub(r'^(@\w+\s*\{\s*)[^,]+,', lambda m: m.group(1) + new_key + ',',
                   raw_entry.strip(), count=1)
    return '\n'.join(line.rstrip() for line in entry.split('\n'))


# --------------------------------------------------------------------------
# identifier extraction
# --------------------------------------------------------------------------

def extract_arxiv_id(url: str) -> str | None:
    m = ARXIV_RE.search(url or '')
    return m.group(1) if m else None


def extract_doi(url: str) -> str | None:
    """Pull a DOI out of a publisher URL, including the common indirect forms."""
    if not url:
        return None
    decoded = unquote(url)

    m = DOI_RE.search(decoded)
    if m:
        return m.group(1).rstrip('.').rstrip('/')

    m = NATURE_RE.search(decoded)
    if m:
        return f"10.1038/{m.group(1)}"

    m = MDPI_RE.search(decoded)
    if m:
        return f"10.3390/{m.group(1)}{m.group(2)}{m.group(3).zfill(2)}{m.group(4).zfill(4)}"

    return None


# --------------------------------------------------------------------------
# network sources
# --------------------------------------------------------------------------

def fetch_by_doi(doi: str, session) -> str | None:
    """Ask doi.org for a BibTeX rendering of this DOI."""
    try:
        resp = session.get(
            f"https://doi.org/{doi}",
            headers={'Accept': 'application/x-bibtex; charset=utf-8',
                     'User-Agent': f'XRAI4AEC-bibtex-sync (mailto:{CROSSREF_MAILTO})'},
            timeout=25,
            allow_redirects=True,
        )
        if resp.status_code == 200 and resp.text.lstrip().startswith('@'):
            return resp.text.strip()
    except Exception as exc:
        print(f"      doi lookup failed ({doi}): {exc}", file=sys.stderr)
    return None


def fetch_by_arxiv(arxiv_id: str) -> str | None:
    """Build a BibTeX entry from arXiv metadata."""
    try:
        import arxiv
        client = arxiv.Client()
        results = list(client.results(arxiv.Search(id_list=[arxiv_id], max_results=1)))
        if not results:
            return None
        paper = results[0]
        authors = ' and '.join(a.name for a in paper.authors)
        return (
            "@misc{PLACEHOLDER,\n"
            f"  title = {{{latex_escape(paper.title)}}},\n"
            f"  author = {{{latex_escape(authors)}}},\n"
            f"  year = {{{paper.published.year}}},\n"
            f"  eprint = {{{arxiv_id}}},\n"
            "  archivePrefix = {arXiv},\n"
            f"  url = {{https://arxiv.org/abs/{arxiv_id}}}\n"
            "}"
        )
    except Exception as exc:
        print(f"      arxiv lookup failed ({arxiv_id}): {exc}", file=sys.stderr)
    return None


# --------------------------------------------------------------------------
# generated fallback
# --------------------------------------------------------------------------

def upsert_bibtex_field(yaml_text: str, updates: dict[str, str]) -> str:
    """Insert or replace each paper's `bibtex:` block in the raw YAML text.

    Done textually rather than via yaml.safe_dump so the abstracts keep their
    folded block style and the diff stays limited to the field being added.
    """
    lines = yaml_text.splitlines()

    # Entry boundaries: every top-level list item starts at column 0 with '- '.
    starts = [i for i, ln in enumerate(lines) if ln.startswith('- ')]
    bounds = [(s, starts[i + 1] if i + 1 < len(starts) else len(lines))
              for i, s in enumerate(starts)]

    out: list[str] = []
    prev_end = 0
    for start, end in bounds:
        out.extend(lines[prev_end:start])
        block = lines[start:end]

        m = re.match(r'-\s+id:\s*(.+?)\s*$', block[0])
        pid = m.group(1).strip().strip('"\'') if m else None

        # Entries we are not updating are copied through untouched. Stripping
        # their bibtex block unconditionally -- as this used to -- deleted the
        # citation of every paper not in `updates`, which is every paper but the
        # new one on a normal incremental run.
        if pid not in updates:
            out.extend(block)
            prev_end = end
            continue

        # Drop the existing bibtex block (the field plus its indented body)
        # before writing the replacement.
        cleaned, skipping = [], False
        for ln in block:
            if re.match(r'^  bibtex:\s*[|>]', ln):
                skipping = True
                continue
            if skipping:
                # The literal block ends at the next key or a non-indented line
                if ln.strip() and not ln.startswith('    '):
                    skipping = False
                else:
                    continue
            cleaned.append(ln)

        # Trailing blank lines belong after the new field, not before it
        while cleaned and not cleaned[-1].strip():
            cleaned.pop()

        cleaned.append('  bibtex: |-')
        for bl in updates[pid].splitlines():
            cleaned.append(f'    {bl}' if bl.strip() else '')

        out.extend(cleaned)
        prev_end = end

    out.extend(lines[prev_end:])
    return '\n'.join(out) + '\n'


def generate_misc(paper: dict) -> str:
    """Build an @misc entry from the YAML fields alone.

    Used for the web resources in the list (standards bodies, project pages,
    vendor articles) that have no DOI and no arXiv record. @misc with a url and
    urldate is the correct entry type for those, not a degraded fallback.
    """
    authors = paper.get('authors') or ''
    if isinstance(authors, list):
        authors = ', '.join(authors)
    author_field = ' and '.join(a.strip() for a in str(authors).split(',') if a.strip())

    lines = [f"@misc{{{paper['id']},"]
    lines.append(f"  title = {{{latex_escape(paper.get('title', ''))}}},")
    if author_field:
        lines.append(f"  author = {{{latex_escape(author_field)}}},")
    if paper.get('year'):
        lines.append(f"  year = {{{paper['year']}}},")
    if paper.get('paper'):
        lines.append(f"  howpublished = {{\\url{{{paper['paper']}}}}},")
        lines.append(f"  url = {{{paper['paper']}}},")
    lines.append(f"  urldate = {{{date.today().isoformat()}}},")
    lines.append(f"  note = {{{latex_escape(paper.get('primary_category', ''))}}}")
    lines.append("}")
    return '\n'.join(lines)


# --------------------------------------------------------------------------
# resolution
# --------------------------------------------------------------------------

def resolve(paper: dict, bib_entries: list[dict], titles: list[str],
            by_title: dict[str, dict], by_key: dict[str, dict],
            by_doi: dict[str, dict], session, offline: bool) -> tuple[str, str, float]:
    """Return (bibtex, source_label, confidence) for one paper."""
    pid = paper['id']
    url = str(paper.get('paper') or '')

    # 1. citation key
    if pid in by_key:
        return rekey(by_key[pid]['raw'], pid), 'main.bib:key', 1.0

    # 2. DOI recorded in main.bib
    doi = extract_doi(url)
    if doi and doi.lower() in by_doi:
        return rekey(by_doi[doi.lower()]['raw'], pid), 'main.bib:doi', 1.0

    # 3. exact title
    tnorm = norm_title(paper.get('title'))
    if tnorm and tnorm in by_title:
        return rekey(by_title[tnorm]['raw'], pid), 'main.bib:title', 1.0

    # 4. fuzzy title
    if tnorm:
        close = difflib.get_close_matches(tnorm, titles, n=1, cutoff=FUZZY_THRESHOLD)
        if close:
            ratio = difflib.SequenceMatcher(None, tnorm, close[0]).ratio()
            return rekey(by_title[close[0]]['raw'], pid), 'main.bib:fuzzy', ratio

    if not offline:
        # 5. arXiv
        arxiv_id = extract_arxiv_id(url)
        if arxiv_id:
            entry = fetch_by_arxiv(arxiv_id)
            if entry:
                return rekey(entry, pid), 'arxiv', 1.0

        # 6. DOI content negotiation
        if doi:
            entry = fetch_by_doi(doi, session)
            if entry:
                return rekey(entry, pid), 'doi.org', 1.0

    # 7. generated
    return generate_misc(paper), 'generated', 1.0


_INDEX_CACHE: dict | None = None


def resolve_single(paper: dict, offline: bool = False) -> tuple[str, str]:
    """Resolve one paper's BibTeX through the full cascade.

    Used by the web editor so a citation appears the moment a paper is fetched,
    rather than only after saving. main.bib is parsed once and cached, since
    this runs per request.
    """
    global _INDEX_CACHE
    if _INDEX_CACHE is None:
        entries = load_bib_entries(DEFAULT_BIB) if DEFAULT_BIB.exists() else []
        _INDEX_CACHE = {
            'entries': entries,
            'by_key': {e['key']: e for e in entries if e['key']},
            'by_title': {e['title_norm']: e for e in entries if e['title_norm']},
            'by_doi': {e['doi']: e for e in entries if e['doi']},
        }

    idx = _INDEX_CACHE
    session = None
    if not offline:
        try:
            import requests
            session = requests.Session()
        except ImportError:
            offline = True

    return resolve(paper, idx['entries'], list(idx['by_title']), idx['by_title'],
                   idx['by_key'], idx['by_doi'], session, offline)[:2]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--yaml', default=str(DEFAULT_YAML))
    ap.add_argument('--bib', default=str(DEFAULT_BIB))
    ap.add_argument('--refresh', action='store_true',
                    help='re-resolve entries that already have bibtex')
    ap.add_argument('--check', action='store_true',
                    help='report papers missing bibtex and exit non-zero; write nothing')
    ap.add_argument('--offline', action='store_true',
                    help='skip arXiv and DOI lookups')
    ap.add_argument('--dry-run', action='store_true',
                    help='resolve and report, but do not write the YAML')
    args = ap.parse_args()

    yaml_path = Path(args.yaml)
    papers = yaml.safe_load(yaml_path.read_text(encoding='utf-8')) or []

    if args.check:
        missing = [p['id'] for p in papers if not str(p.get('bibtex') or '').strip()]
        if missing:
            print(f"{len(missing)} paper(s) have no bibtex entry:")
            for pid in missing:
                print(f"  - {pid}")
            print("\nRun: python src/bibtex_sync.py")
            return 1
        print(f"all {len(papers)} papers have a bibtex entry")
        return 0

    bib_path = Path(args.bib)
    if bib_path.exists():
        bib_entries = load_bib_entries(bib_path)
        print(f"loaded {len(bib_entries)} entries from {bib_path.name}")
    else:
        bib_entries = []
        print(f"WARNING: {bib_path} not found; falling back to lookups only")

    by_key = {e['key']: e for e in bib_entries if e['key']}
    by_title = {e['title_norm']: e for e in bib_entries if e['title_norm']}
    by_doi = {e['doi']: e for e in bib_entries if e['doi']}
    titles = list(by_title)

    session = None
    if not args.offline:
        import requests
        session = requests.Session()

    stats: dict[str, int] = {}
    fuzzy_report: list[tuple[str, float, str]] = []
    updates: dict[str, str] = {}

    for paper in papers:
        if not args.refresh and str(paper.get('bibtex') or '').strip():
            stats['already present'] = stats.get('already present', 0) + 1
            continue

        entry, source, confidence = resolve(
            paper, bib_entries, titles, by_title, by_key, by_doi, session, args.offline
        )
        updates[paper['id']] = entry
        stats[source] = stats.get(source, 0) + 1

        if source == 'main.bib:fuzzy':
            fuzzy_report.append((paper['id'], confidence, paper.get('title', '')[:70]))
        if source in ('arxiv', 'doi.org'):
            time.sleep(1.0)  # be polite to the APIs

    print("\nresolution summary:")
    for source, count in sorted(stats.items(), key=lambda kv: -kv[1]):
        print(f"  {count:4d}  {source}")

    if fuzzy_report:
        print(f"\n{len(fuzzy_report)} fuzzy title match(es) -- review these:")
        for pid, ratio, title in sorted(fuzzy_report, key=lambda r: r[1]):
            print(f"  {ratio:.3f}  {pid:24s}  {title}")

    if args.dry_run:
        print(f"\ndry run: {len(updates)} entrie(s) would be written")
        return 0

    if updates:
        original = yaml_path.read_text(encoding='utf-8')
        updated = upsert_bibtex_field(original, updates)

        # Re-parse before overwriting: a malformed insertion must never land.
        reparsed = yaml.safe_load(updated)
        if len(reparsed) != len(papers):
            print(f"ERROR: entry count changed ({len(papers)} -> {len(reparsed)}); aborting",
                  file=sys.stderr)
            return 1
        for before, after in zip(papers, reparsed):
            if before['id'] != after['id']:
                print(f"ERROR: entry order changed at {before['id']}; aborting", file=sys.stderr)
                return 1
            for field in ('title', 'authors', 'year', 'abstract', 'paper', 'tags'):
                if before.get(field) != after.get(field):
                    print(f"ERROR: {before['id']}.{field} was altered; aborting", file=sys.stderr)
                    return 1
        missing = [pid for pid in updates if not str(
            next(p for p in reparsed if p['id'] == pid).get('bibtex') or '').strip()]
        if missing:
            print(f"ERROR: {len(missing)} entrie(s) did not round-trip: {missing[:5]}",
                  file=sys.stderr)
            return 1

        # Nothing outside `updates` may lose its citation. An earlier version of
        # the text surgery stripped every entry's block while only rewriting the
        # ones it had resolved, which silently deleted 232 citations on an
        # incremental run.
        collateral = [
            before['id'] for before, after in zip(papers, reparsed)
            if before['id'] not in updates
            and str(before.get('bibtex') or '').strip()
            and not str(after.get('bibtex') or '').strip()
        ]
        if collateral:
            print(f"ERROR: {len(collateral)} untouched entrie(s) lost their bibtex "
                  f"({collateral[:5]}); refusing to write", file=sys.stderr)
            return 1

        yaml_path.write_text(updated, encoding='utf-8')
        print(f"\nwrote {len(updates)} entrie(s) to {yaml_path.name}")
    else:
        print("\nnothing to do")
    return 0


if __name__ == '__main__':
    sys.exit(main())
