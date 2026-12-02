"""Bibliographic facts for a new entry, from arXiv or Crossref.

Only facts that a registry knows are filled in here: title, authors, year,
abstract, links and identifiers. When arXiv refuses this machine, Semantic
Scholar stands in for it; when the record has no abstract, OpenAlex, Semantic
Scholar and Elsevier are asked in turn (src/registries.py, keys optional). Classification (theme, sub-themes, tags,
type) is left empty on purpose -- that is a judgement for a person, or for an
agent whose proposal a person then checks.
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from database import derive_id, now_stamp  # noqa: E402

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


def arxiv_entry(r) -> dict:
    """The facts of one arXiv API result (an `arxiv.Result`), as entry fields."""
    arxiv_id = r.get_short_id().split("v")[0]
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


ARXIV_TIMEOUT = 30


def arxiv_client(**options):
    """An arXiv API client whose requests cannot wait for ever.

    The library sends its requests without a timeout, so a connection that
    stalls (a suspended laptop, a network change) would hang the caller for
    good. Every request made through this client gives up after ARXIV_TIMEOUT
    seconds instead.
    """
    import functools

    import arxiv
    client = arxiv.Client(**options)
    client._session.request = functools.partial(client._session.request, timeout=ARXIV_TIMEOUT)
    return client


def from_arxiv(arxiv_id: str, sources: dict | None = None) -> dict:
    """The facts arXiv holds for a paper; Semantic Scholar's if arXiv cannot be reached.

    arXiv blocks an address that asks too much for about a day (HTTP 403/429).
    `sources`, if given, records which registry answered under the key 'facts'.
    """
    import arxiv
    try:
        results = list(arxiv_client().results(arxiv.Search(id_list=[arxiv_id], max_results=1)))
    except Exception as exc:  # blocked, rate-limited or offline
        from registries import semantic_scholar
        facts = semantic_scholar(arxiv_id=arxiv_id)
        if not facts.get("title"):
            raise MetadataError(f"arXiv could not be reached ({exc}) and Semantic Scholar has no "
                                f"record of {arxiv_id}") from exc
        if sources is not None:
            sources["facts"] = "Semantic Scholar"
        return facts
    if not results:
        raise MetadataError(f"arXiv has no paper {arxiv_id}")
    if sources is not None:
        sources["facts"] = "arXiv"
    return arxiv_entry(results[0])


# Tags that sit inside a word or a formula. Removing them must not leave a
# space behind: CO<sub>2</sub> is "CO2", not "CO 2".
_INLINE_TAG = re.compile(
    r"</?(?:jats:|mml:)?(?:sub|sup|inf|i|b|em|strong|scp|sc|tt|u|italic|bold|span|font)(?:\s[^<>]*)?/?>", re.I)
_ANY_TAG = re.compile(r"</?[A-Za-z][^<>]*>")


def _without_tags(text: str) -> str:
    return _ANY_TAG.sub(" ", _INLINE_TAG.sub("", text))


def plain_text(markup) -> str:
    """Registry text with its JATS/HTML tags and entities removed, on one line.

    Only things shaped like a tag go: "a < b" in a title is left alone.
    Registries sometimes escape twice ("P&amp;amp;ID", "&lt;i&gt;n&lt;/i&gt;"),
    so entities are resolved until the text stops changing, and tags that
    only appear then are removed too.
    """
    text = _without_tags(str(markup or ""))
    for _ in range(2):
        resolved = html.unescape(text)
        if resolved == text:
            break
        text = _without_tags(resolved)
    return " ".join(text.split())


def crossref_entry(w: dict) -> dict:
    """The facts of one Crossref work record, as entry fields."""
    doi = str(w.get("DOI") or "").lower()
    authors = ", ".join(
        " ".join(p for p in (a.get("given"), a.get("family")) if p) or a.get("name", "")
        for a in w.get("author", [])
    )
    parts = (w.get("published") or w.get("issued") or {}).get("date-parts", [[None]])[0]
    entry = {
        "title": plain_text(((w.get("title") or [""]) + [""])[0]),
        "authors": authors,
        "year": str(parts[0]) if parts and parts[0] else "",
        "abstract": re.sub(r"^\s*Abstract\s+", "", plain_text(w.get("abstract"))),
        "paper": w.get("URL") or f"https://doi.org/{doi}",
        "doi": doi,
    }
    if parts and len(parts) == 3:
        entry["publication_date"] = f"{parts[0]:04d}-{parts[1]:02d}-{parts[2]:02d}"
        entry["date_source"] = "manual"
    return entry


def from_crossref(doi: str, sources: dict | None = None) -> dict:
    from registries import RegistryError, get_json
    try:
        data = get_json(f"https://api.crossref.org/works/{doi}", timeout=30)
    except RegistryError as exc:
        if exc.status == 404:
            raise MetadataError(f"Crossref has no record of DOI {doi}") from exc
        raise MetadataError(f"Crossref lookup of {doi} failed: {exc}") from exc
    if sources is not None:
        sources["facts"] = "Crossref"
    return crossref_entry({**data["message"], "DOI": doi})


def draft_entry(source: str, taken=(), *, fill_abstract: bool = True, sources: dict | None = None) -> dict:
    """A new entry with its facts filled and its classification left blank.

    With `fill_abstract`, a missing abstract is looked up in OpenAlex, Semantic
    Scholar and Elsevier. `sources`, if given, is filled with the registry each
    part came from: {'facts': 'Crossref', 'abstract': 'OpenAlex'}.
    """
    kind, ident = identify(source)
    origin: dict = {}
    facts = from_arxiv(ident, origin) if kind == "arxiv" else from_crossref(ident, origin)
    if facts.get("abstract"):
        origin["abstract"] = origin.get("facts", "")
    elif fill_abstract:
        from registries import find_abstract
        text, where = find_abstract(facts.get("doi", ""), facts.get("arxiv_id", ""))
        if text:
            facts["abstract"], origin["abstract"] = text, where
    if sources is not None:
        sources.update(origin)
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
        "added_date": now_stamp(),
        "bibtex": "",
    }
