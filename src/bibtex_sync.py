#!/usr/bin/env python3
"""Populate the `bibtex` field of every paper in the database (data/papers/).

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
import os
import re
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from database import DATA_DIR, load_papers, write_paper  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BIB = REPO_ROOT / "main.bib"

FUZZY_THRESHOLD = 0.90

# doi.org and Crossref give "polite" clients that identify a contact address a
# more reliable service, but that is the maintainer's choice to make: nothing
# personal is sent unless XRAI_CONTACT_EMAIL is set in the environment.
CONTACT_EMAIL = os.environ.get("XRAI_CONTACT_EMAIL", "").strip()
USER_AGENT = "XRAI4AEC-bibtex-sync" + (f" (mailto:{CONTACT_EMAIL})" if CONTACT_EMAIL else "")

ARXIV_RE = re.compile(r'arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5})(?:v\d+)?', re.I)
DOI_RE = re.compile(r'\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)')
# Publisher URLs that embed a DOI suffix rather than the DOI itself.
NATURE_RE = re.compile(r'nature\.com/articles/([a-z0-9\-]+)', re.I)
MDPI_RE = re.compile(r'mdpi\.com/(\d{4}-\d{3}[\dxX])/(\d+)/(\d+)/(\d+)', re.I)

# MDPI URLs carry the journal's ISSN, but its DOIs use a journal code:
# mdpi.com/2075-5309/14/7/2137 is 10.3390/buildings14072137. This used to splice
# the ISSN into the DOI, which never resolved, so every MDPI paper fell through
# to a generated @misc entry. Each code below was confirmed against doi.org.
MDPI_JOURNAL_CODES = {
    '2075-5309': 'buildings', '1996-1073': 'en', '2571-9408': 'heritage',
    '2071-1050': 'su', '2413-8851': 'urbansci', '2079-9292': 'electronics',
    '2076-3417': 'app', '2079-8954': 'systems', '2076-3298': 'environments',
    '2412-3811': 'infrastructures', '1424-8220': 's', '2220-9964': 'ijgi',
}
# Heritage Science is hosted on nature.com now, but articles published before
# it moved (2025) keep their Springer DOI prefix.
HERITAGE_SCIENCE_LEGACY_RE = re.compile(r'^s40494-0(?:1\d|2[0-4])-')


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
        prefix = '10.1186' if HERITAGE_SCIENCE_LEGACY_RE.match(m.group(1)) else '10.1038'
        return f"{prefix}/{m.group(1)}"

    m = MDPI_RE.search(decoded)
    if m:
        code = MDPI_JOURNAL_CODES.get(m.group(1).upper())
        if code:
            return f"10.3390/{code}{m.group(2)}{m.group(3).zfill(2)}{m.group(4).zfill(4)}"
        # An unknown journal: better no DOI than a made-up one.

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
                     'User-Agent': USER_AGENT},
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
    doi = str(paper.get('doi') or '').strip() or extract_doi(url)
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
        arxiv_id = str(paper.get('arxiv_id') or '').strip() or extract_arxiv_id(url)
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
    ap.add_argument('--data', default=str(DATA_DIR),
                    help='directory holding one YAML file per paper')
    ap.add_argument('--bib', default=str(DEFAULT_BIB))
    ap.add_argument('--refresh', action='store_true',
                    help='re-resolve entries that already have bibtex')
    ap.add_argument('--check', action='store_true',
                    help='report papers missing bibtex and exit non-zero; write nothing')
    ap.add_argument('--offline', action='store_true',
                    help='skip arXiv and DOI lookups')
    ap.add_argument('--dry-run', action='store_true',
                    help='resolve and report, but write nothing')
    args = ap.parse_args()

    data_dir = Path(args.data)
    papers = load_papers(data_dir, fill_defaults=False)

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
        # One file per paper: only the entries that gained a citation are
        # touched, and each write is the whole (small) file in canonical form.
        for paper in papers:
            if paper['id'] in updates:
                paper['bibtex'] = updates[paper['id']]
                write_paper(paper, data_dir)
        print(f"\nwrote {len(updates)} entrie(s) under {data_dir.name}/")
    else:
        print("\nnothing to do")
    return 0


if __name__ == '__main__':
    sys.exit(main())
