"""Scholarly registries other than arXiv and Crossref, and polite HTTP to all of them.

The facts of an entry come from arXiv or Crossref (src/metadata.py). These
registries fill what those two leave out, chiefly the abstract, which Crossref
lacks for many publishers (Elsevier withholds almost all of its abstracts), and
stand in for arXiv when its API refuses this machine.

Every key is optional and read from the environment:

    OPENALEX_API_KEY   OpenAlex (free at openalex.org; without it a small shared daily budget)
    S2_API_KEY         Semantic Scholar (free on request; without it a shared, often-saturated pool)
    ELSEVIER_API_KEY   Elsevier (free at dev.elsevier.com; abstracts are only returned to
                       subscribing networks, e.g. a university network or VPN)

`get_json` paces requests per host and retries once a registry says it is busy
(HTTP 429/503), waiting as long as it asks. Each lookup returns '' or {} when the
registry has nothing or cannot be reached: a fallback must never break drafting.
"""
from __future__ import annotations

import os
import re
import threading
import time
from urllib.parse import urlsplit

TIMEOUT = 20
RETRIES = 3
MAX_PAUSE = 30.0
# Seconds between two requests to one host. Semantic Scholar allows one request a
# second per key; Crossref's public pool five a second; arXiv asks for three seconds.
PACE = {
    "api.crossref.org": 0.25,
    "api.openalex.org": 0.15,
    "api.semanticscholar.org": 1.1,
    "api.elsevier.com": 0.2,
    "export.arxiv.org": 3.0,
}
_LAST: dict[str, float] = {}
_LOCK = threading.Lock()


class RegistryError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _wait_turn(host: str) -> None:
    with _LOCK:
        wait = _LAST.get(host, 0.0) + PACE.get(host, 0.0) - time.monotonic()
        _LAST[host] = time.monotonic() + max(wait, 0.0)
    if wait > 0:
        time.sleep(wait)


def _pause(resp, attempt: int) -> float:
    try:
        return min(max(float(resp.headers.get("Retry-After", "")), 1.0), MAX_PAUSE)
    except ValueError:
        return min(2.0 * attempt, MAX_PAUSE)


def get_json(url: str, params: dict | None = None, headers: dict | None = None,
             json_body=None, timeout: int = TIMEOUT):
    """GET (or POST, with `json_body`) a JSON resource, paced per host, retrying when busy.

    Raises RegistryError, with the HTTP status when there is one (404: no such record).
    """
    import requests
    from bibtex_sync import USER_AGENT
    host = urlsplit(url).netloc
    hdrs = {"User-Agent": USER_AGENT, **(headers or {})}
    resp = None
    for attempt in range(1, RETRIES + 1):
        _wait_turn(host)
        try:
            if json_body is None:
                resp = requests.get(url, params=params, headers=hdrs, timeout=timeout)
            else:
                resp = requests.post(url, params=params, headers=hdrs, json=json_body, timeout=timeout)
        except requests.RequestException as exc:
            if attempt == RETRIES:
                raise RegistryError(f"{host} could not be reached: {exc}") from exc
            time.sleep(2.0 * attempt)
            continue
        if resp.status_code not in (429, 503) or attempt == RETRIES:
            break
        time.sleep(_pause(resp, attempt))
    if resp.status_code == 429:
        raise RegistryError(f"{host} is rate-limiting requests (HTTP 429)", 429)
    if resp.status_code >= 400:
        raise RegistryError(f"{host} answered HTTP {resp.status_code}", resp.status_code)
    try:
        return resp.json()
    except ValueError as exc:
        raise RegistryError(f"{host} did not answer with JSON") from exc


def _key(name: str) -> str:
    return os.environ.get(name, "").strip()


def _clean(text) -> str:
    from metadata import plain_text
    return re.sub(r"^\s*(?:Abstract|Summary)[:.\s]+", "", plain_text(text), flags=re.I)


# ---- OpenAlex -----------------------------------------------------------------

def openalex_params(extra: dict | None = None) -> dict:
    from bibtex_sync import CONTACT_EMAIL
    params = dict(extra or {})
    if _key("OPENALEX_API_KEY"):
        params["api_key"] = _key("OPENALEX_API_KEY")
    if CONTACT_EMAIL:
        params["mailto"] = CONTACT_EMAIL
    return params


def inverted_abstract(inverted) -> str:
    """OpenAlex stores an abstract as {word: [positions]}; this puts it back in order."""
    if not isinstance(inverted, dict):
        return ""
    words = sorted((pos, word) for word, places in inverted.items() for pos in places or [])
    return " ".join(word for _, word in words)


def openalex_abstract(doi: str = "", arxiv_id: str = "") -> str:
    doi = doi or (f"10.48550/arXiv.{arxiv_id}" if arxiv_id else "")
    if not doi:
        return ""
    try:
        data = get_json(f"https://api.openalex.org/works/doi:{doi}",
                        openalex_params({"select": "abstract_inverted_index"}))
    except RegistryError:
        return ""
    return _clean(inverted_abstract(data.get("abstract_inverted_index")))


# ---- Semantic Scholar -----------------------------------------------------------

S2_FIELDS = "title,authors,year,publicationDate,abstract,externalIds"


def _s2_id(doi: str = "", arxiv_id: str = "") -> str:
    return f"ARXIV:{arxiv_id}" if arxiv_id else (f"DOI:{doi}" if doi else "")


def semantic_scholar(doi: str = "", arxiv_id: str = "") -> dict:
    """The Semantic Scholar record for a paper, as entry fields, or {}."""
    ident = _s2_id(doi, arxiv_id)
    if not ident:
        return {}
    headers = {"x-api-key": _key("S2_API_KEY")} if _key("S2_API_KEY") else {}
    try:
        p = get_json(f"https://api.semanticscholar.org/graph/v1/paper/{ident}",
                     {"fields": S2_FIELDS}, headers=headers)
    except RegistryError:
        return {}
    return s2_entry(p)


def s2_entry(p: dict) -> dict:
    from metadata import plain_text
    if not isinstance(p, dict) or not p.get("title"):
        return {}
    ext = p.get("externalIds") or {}
    arxiv_id = str(ext.get("ArXiv") or "")
    doi = str(ext.get("DOI") or "").lower()
    if doi.startswith("10.48550/arxiv"):
        doi = ""
    entry = {
        "title": plain_text(p["title"]),
        "authors": ", ".join(plain_text(a.get("name")) for a in p.get("authors") or [] if a.get("name")),
        "year": str(p.get("year") or ""),
        "abstract": _clean(p.get("abstract")),
        "paper": f"https://arxiv.org/pdf/{arxiv_id}.pdf" if arxiv_id else (f"https://doi.org/{doi}" if doi else ""),
        "doi": doi,
        "arxiv_id": arxiv_id,
    }
    day = str(p.get("publicationDate") or "")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        entry["publication_date"], entry["date_source"] = day, "manual"
    return {k: v for k, v in entry.items() if v}


def semantic_scholar_abstract(doi: str = "", arxiv_id: str = "") -> str:
    return semantic_scholar(doi, arxiv_id).get("abstract", "")


# ---- Elsevier -------------------------------------------------------------------

ELSEVIER_PREFIXES = ("10.1016/",)


def elsevier_abstract(doi: str) -> str:
    """The abstract from Elsevier's Article Retrieval API, for Elsevier DOIs, with ELSEVIER_API_KEY set."""
    if not (_key("ELSEVIER_API_KEY") and doi.lower().startswith(ELSEVIER_PREFIXES)):
        return ""
    try:
        data = get_json(f"https://api.elsevier.com/content/article/doi/{doi}",
                        {"view": "META_ABS"},
                        headers={"X-ELS-APIKey": _key("ELSEVIER_API_KEY"), "Accept": "application/json"})
    except RegistryError:
        return ""
    core = (data.get("full-text-retrieval-response") or {}).get("coredata") or {}
    return _clean(core.get("dc:description"))


# ---- the fallback chain ---------------------------------------------------------

ABSTRACT_SOURCES = (
    ("OpenAlex", lambda doi, ax: openalex_abstract(doi, ax)),
    ("Semantic Scholar", lambda doi, ax: semantic_scholar_abstract(doi, ax)),
    ("Elsevier", lambda doi, ax: elsevier_abstract(doi)),
)
MIN_ABSTRACT = 100     # shorter than this is a stub ("No abstract available."), not an abstract


def find_abstract(doi: str = "", arxiv_id: str = "") -> tuple[str, str]:
    """(abstract, registry name) from the first registry that has one, or ('', '')."""
    for name, lookup in ABSTRACT_SOURCES:
        try:
            text = lookup(doi, arxiv_id)
        except Exception:      # a fallback must never break drafting
            text = ""
        if len(text) >= MIN_ABSTRACT:
            return text, name
    return "", ""
