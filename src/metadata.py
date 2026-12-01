"""Bibliographic facts for a new entry, from arXiv or Crossref.

Only facts that a registry knows are filled in here: title, authors, year,
abstract, links and identifiers. Classification (theme, sub-themes, tags,
type) is left empty on purpose -- that is a judgement for a person, or for an
agent whose proposal a person then checks.
"""
from __future__ import annotations

import html
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from database import derive_id  # noqa: E402

ARXIV_RE = re.compile(r"(?:arxiv\.org/(?:abs|pdf)/)?(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?$", re.I)
DOI_RE = re.compile(r"(10\.\d{4,9}/\S+)")


class MetadataError(Exception):
    pass


def identify(source: str) -> tuple[str, str]:
    """('arxiv', id) or ('doi', doi) for an id or a URL containing one."""
    source = source.strip()
    m = ARXIV_RE.search(source)
    if m and ("arxiv" in source.lower() or re.fullmatch(r"\d{4}\.\d{4,5}(v\d+)?", source)):
        return "arxiv", m.group(1)
    m = DOI_RE.search(source)
    if m:
        return "doi", m.group(1).rstrip(".").rstrip("/")
    raise MetadataError(f"'{source}' is neither an arXiv id/URL nor a DOI/DOI URL. "
                        f"For other sources, write data/papers/<id>.yaml by hand.")


def from_arxiv(arxiv_id: str) -> dict:
    import arxiv
    results = list(arxiv.Client().results(arxiv.Search(id_list=[arxiv_id], max_results=1)))
    if not results:
        raise MetadataError(f"arXiv has no paper {arxiv_id}")
    r = results[0]
    entry = {
        "title": " ".join(r.title.split()),
        "authors": ", ".join(a.name for a in r.authors),
        "year": str(r.published.year),
        "publication_date": r.published.isoformat(),
        "date_source": "arxiv",
        "abstract": " ".join(r.summary.split()),
        "paper": f"https://arxiv.org/pdf/{arxiv_id}.pdf",
        "arxiv_id": arxiv_id,
    }
    if r.doi:
        entry["doi"] = r.doi.lower()
    return entry


def from_crossref(doi: str) -> dict:
    import requests
    from bibtex_sync import USER_AGENT
    resp = requests.get(f"https://api.crossref.org/works/{doi}",
                        headers={"User-Agent": USER_AGENT}, timeout=30)
    if resp.status_code == 404:
        raise MetadataError(f"Crossref has no record of DOI {doi}")
    resp.raise_for_status()
    w = resp.json()["message"]
    authors = ", ".join(
        " ".join(p for p in (a.get("given"), a.get("family")) if p) or a.get("name", "")
        for a in w.get("author", [])
    )
    parts = (w.get("published") or w.get("issued") or {}).get("date-parts", [[None]])[0]
    abstract = re.sub(r"<[^>]+>", " ", w.get("abstract") or "")
    abstract = re.sub(r"^\s*Abstract\s+", "", " ".join(html.unescape(abstract).split()))
    entry = {
        "title": " ".join(html.unescape((w.get("title") or [""])[0]).split()),
        "authors": authors,
        "year": str(parts[0]) if parts and parts[0] else "",
        "abstract": abstract,
        "paper": w.get("URL") or f"https://doi.org/{doi}",
        "doi": doi.lower(),
    }
    if parts and len(parts) == 3:
        entry["publication_date"] = f"{parts[0]:04d}-{parts[1]:02d}-{parts[2]:02d}"
        entry["date_source"] = "manual"
    return entry


def draft_entry(source: str, taken=()) -> dict:
    """A new entry with its facts filled and its classification left blank."""
    kind, ident = identify(source)
    facts = from_arxiv(ident) if kind == "arxiv" else from_crossref(ident)
    paper_id = derive_id(facts, set(taken))
    if not paper_id:
        raise MetadataError(f"could not derive an id from {facts.get('authors')!r} / {facts.get('title')!r}")
    return {
        "id": paper_id,
        **facts,
        "primary_category": "",
        "subthemes": [],
        "type": "",
        "tags": [],
        "added_date": datetime.now().isoformat(timespec="seconds"),
        "bibtex": "",
    }
