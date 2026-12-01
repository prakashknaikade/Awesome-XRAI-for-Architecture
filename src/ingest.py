"""Turn a link, an identifier or a PDF into a draft entry, recording where each field came from.

Sources, most trustworthy first:

  registry   arXiv or Crossref, reached through an id found in the input
  page       citation_* meta tags on the publisher's page (Highwire/Google Scholar tags)
  model      a language model reading the PDF's first pages -- only when nothing
             above has the field, and always marked for a person to verify

The classification is a separate, optional step (src/classify.py) whose output
the editor shows as suggestions. Nothing here writes to the database.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from database import derive_id, load_papers  # noqa: E402
from metadata import MetadataError, draft_entry, identify  # noqa: E402
import query  # noqa: E402

MAX_DOWNLOAD = 40 * 1024 * 1024
FACT_FIELDS = ("title", "authors", "year", "abstract", "paper", "doi", "arxiv_id", "publication_date")
BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"


class IngestError(Exception):
    pass


class _Meta(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta: dict[str, list[str]] = {}

    def handle_starttag(self, tag, attrs):
        if tag != "meta":
            return
        a = dict(attrs)
        key = (a.get("name") or a.get("property") or "").lower()
        if key and a.get("content"):
            self.meta.setdefault(key, []).append(a["content"].strip())


def page_metadata(html: str) -> dict:
    """Bibliographic citation_* / dc.* meta tags, as entry fields."""
    parser = _Meta()
    try:
        parser.feed(html)
    except Exception:
        return {}
    m = parser.meta
    first = lambda *keys: next((m[k][0] for k in keys if m.get(k)), "")  # noqa: E731
    authors = m.get("citation_author") or m.get("dc.creator") or []
    # "Family, Given" -> "Given Family"
    authors = [" ".join(reversed([x.strip() for x in a.split(",", 1)])) if "," in a else a for a in authors]
    date = first("citation_publication_date", "citation_date", "citation_online_date", "dc.date")
    year = re.search(r"(19|20)\d{2}", date)
    out = {
        "title": first("citation_title", "dc.title"),
        "authors": ", ".join(authors),
        "year": year.group(0) if year else "",
        "abstract": first("citation_abstract", "dc.description", "description"),
        "doi": first("citation_doi", "dc.identifier").removeprefix("doi:").removeprefix("https://doi.org/"),
        "pdf_url": first("citation_pdf_url"),
    }
    if out["doi"] and not out["doi"].startswith("10."):
        out["doi"] = ""
    return {k: v for k, v in out.items() if v}


def pdf_text(data: bytes, pages: int = 2) -> str:
    """Text of the first pages, via poppler's pdftotext (also needed for thumbnails)."""
    if not shutil.which("pdftotext"):
        raise IngestError("reading PDFs needs poppler's pdftotext (apt install poppler-utils / brew install poppler)")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "in.pdf"
        path.write_bytes(data)
        # Reading order (no -layout): two-column pages come out column by column.
        result = subprocess.run(["pdftotext", "-f", "1", "-l", str(pages), str(path), "-"],
                                capture_output=True, timeout=60)
    if result.returncode != 0:
        raise IngestError("that file could not be read as a PDF")
    return result.stdout.decode("utf-8", errors="replace")


def _word_seq(text: str) -> list[str]:
    import unicodedata
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"-\s*\n\s*", "", text)           # re-join hyphenated line breaks
    return re.findall(r"[a-z0-9]+", text)


def appears_in(passage: str, document: str, n: int = 4, threshold: float = 0.6) -> bool:
    """Is `passage` (mostly) copied from `document`?

    Compares runs of n words, so it survives line breaks, hyphenation,
    ligatures and columns interleaved by text extraction, but not a passage the
    model composed itself.
    """
    p, d = _word_seq(passage), _word_seq(document)
    grams = {tuple(p[i:i + n]) for i in range(len(p) - n + 1)}
    if not grams:
        return False
    doc = {tuple(d[i:i + n]) for i in range(len(d) - n + 1)}
    return len(grams & doc) / len(grams) >= threshold


EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}, "authors": {"type": "array", "items": {"type": "string"}},
                   "year": {"type": "string"}, "abstract": {"type": "string"}},
    "required": ["title", "authors", "year", "abstract"],
}


def facts_from_pdf_text(text: str) -> dict:
    """Ask the model to copy title, authors, year and abstract off the first pages."""
    from llm import complete_json
    got = complete_json(
        "You extract bibliographic facts from the first pages of a research paper. Copy text exactly as "
        "printed; never guess. Authors as 'Given Family'. Use an empty string for anything not printed.",
        text[:12000], EXTRACT_SCHEMA)
    out = {"title": " ".join(str(got.get("title", "")).split()),
           "authors": ", ".join(" ".join(str(a).split()) for a in got.get("authors") or []),
           "year": str(got.get("year", "")).strip()[:4],
           "abstract": " ".join(str(got.get("abstract", "")).split())}
    if out["abstract"] and not appears_in(out["abstract"], text):
        out["abstract"] = ""   # not in the document, so the model wrote it
    return {k: v for k, v in out.items() if v}


def _fetch(url: str):
    import requests
    resp = requests.get(url, headers={"User-Agent": BROWSER_UA, "Accept": "text/html,application/pdf;q=0.9,*/*;q=0.5"},
                        timeout=40, stream=True, allow_redirects=True)
    resp.raise_for_status()
    body = b""
    for chunk in resp.iter_content(65536):
        body += chunk
        if len(body) > MAX_DOWNLOAD:
            raise IngestError("that download is larger than 40 MB")
    return resp.url, resp.headers.get("Content-Type", ""), body


def ingest(source: str = "", pdf: bytes | None = None, *, classify: bool = True) -> dict:
    """A draft entry plus provenance, duplicates, warnings and (optionally) suggestions."""
    papers = load_papers(fill_defaults=False)
    taken = {p["id"] for p in papers}
    entry: dict = {}
    provenance: dict[str, str] = {}
    warnings: list[str] = []
    text = ""

    def take(fields: dict, origin: str):
        for k, v in fields.items():
            if k in FACT_FIELDS and v and not entry.get(k):
                entry[k] = v
                provenance[k] = origin

    def try_registry(candidate: str) -> bool:
        try:
            identify(candidate)
        except MetadataError:
            return False
        try:
            take(draft_entry(candidate, taken), "registry")
            return True
        except MetadataError as exc:
            warnings.append(str(exc))
            return False
        except Exception as exc:  # network trouble: fall through to the other sources
            warnings.append(f"registry lookup failed: {exc}")
            return False

    source = (source or "").strip()
    if source and not pdf and not try_registry(source):
        if not source.startswith("http"):
            raise IngestError("give an arXiv id, a DOI, a URL or a PDF")
        try:
            final_url, ctype, body = _fetch(source)
        except IngestError:
            raise
        except Exception as exc:
            raise IngestError(f"could not fetch {source}: {exc}")
        entry["paper"], provenance["paper"] = source, "input"
        if body[:5] == b"%PDF-" or "pdf" in ctype:
            pdf = body
        else:
            meta = page_metadata(body.decode("utf-8", errors="replace"))
            if not (meta.get("doi") and try_registry(meta["doi"])):
                take(meta, "page")
            if not entry.get("abstract") and meta.get("pdf_url"):
                try:
                    _, _, maybe_pdf = _fetch(meta["pdf_url"])
                    if maybe_pdf[:5] == b"%PDF-":
                        pdf = maybe_pdf
                except Exception:
                    pass

    # Registries often lack the abstract (Crossref has few for some publishers);
    # the landing page's meta tags may still carry it.
    if not pdf and not entry.get("abstract") and source.startswith("http") and "page" not in provenance.values():
        try:
            _, ctype, body = _fetch(source)
            if body[:5] != b"%PDF-":
                take(page_metadata(body.decode("utf-8", errors="replace")), "page")
        except Exception:
            pass
    if not entry.get("abstract"):
        warnings.append("No abstract found: paste it from the paper (it is needed for the classification).")

    if pdf:
        text = pdf_text(pdf)
        ids = re.findall(r"arXiv:\s*(\d{4}\.\d{4,5})", text) + re.findall(r"\b(10\.\d{4,9}/[^\s,;]+)", text)
        if not entry.get("title") and ids and try_registry(ids[0].rstrip(".")):
            pass
        warnings[:] = [w for w in warnings if not w.startswith("No abstract found")]
        missing = [f for f in ("title", "authors", "year", "abstract") if not entry.get(f)]
        if missing:
            try:
                take(facts_from_pdf_text(text), "model")
            except Exception as exc:
                warnings.append(f"could not read the facts from the PDF with the model: {exc}")

    if not entry.get("title"):
        raise IngestError("could not find the paper's title; fill in the form by hand")

    entry["id"] = derive_id(entry, taken) or ""
    entry.setdefault("added_date", datetime.now().isoformat(timespec="seconds"))
    if any(v == "model" for v in provenance.values()):
        warnings.append("Some facts were read from the PDF by a language model. Check them against the paper.")
    if not entry.get("paper"):
        warnings.append("No link to the paper: add one (publisher page, DOI or PDF URL).")

    result = {
        "entry": entry,
        "provenance": provenance,
        "duplicates": query.find_duplicates(title=entry.get("title", ""), doi=entry.get("doi", ""),
                                            arxiv_id=entry.get("arxiv_id", ""), url=entry.get("paper", ""),
                                            papers=papers),
        "warnings": warnings,
        "suggestion": None,
    }
    if classify and entry.get("abstract"):
        from classify import suggest
        from llm import LLMError
        try:
            result["suggestion"] = suggest(entry, papers)
        except LLMError as exc:
            result["warnings"].append(f"No classification suggestion: {exc}")
    elif classify:
        result["warnings"].append("No abstract, so no classification suggestion.")
    return result
