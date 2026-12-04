#!/usr/bin/env python3
"""Bulk smart import: find new papers on a topic, screen and classify them, for a person to verify.

    python src/bulk_import.py "scan-to-BIM with language models, last 6 months"
        [--subtheme NAME ...] [--theme NAME ...] [--from 2026-06-01] [--to 2026-12-01]
        [--max 15] [--sources arxiv,crossref,openalex] [--query "words" ...] [--no-model] [--json]

Where Smart import (src/ingest.py) takes one link, this takes a request:

  plan     the request and the chosen sub-themes become a handful of search
           queries (written by the model; built-in phrases without one) and a
           publication window (given, or read off the request: "last 6 months")
  search   arXiv, Crossref and OpenAlex are asked for work published in that window
  merge    the same paper from several indexes becomes one candidate, and
           whatever the database already holds is dropped
  rank     by how well title and abstract match the request
  screen   best first, until enough fit: the facts from a registry, then the
           model's classification and scope verdict (src/classify.py)

Nothing here writes to the database. Every result is a draft with the origin
of each fact and the model's reasoning attached; the editor queues them for a
person to check one by one.

The indexes are scholarly registries, not the open web, on purpose: a title,
an author list or an abstract may only come from the paper or from a registry.
OpenAlex answers without a key from a small shared daily budget; set
OPENALEX_API_KEY for your own (see src/registries.py for the other keys).
"""
from __future__ import annotations

import calendar
import json
import re
import sys
import threading
import time
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from database import (ARXIV_ID_RE, DOI_RE, REPO_ROOT, derive_id, load_papers, normalize_title,  # noqa: E402
                      now_stamp, slug)
from maintenance import BUILDING_TERMS, looks_in_scope  # noqa: E402
from metadata import (MetadataError, arxiv_client, arxiv_entry, crossref_entry, from_arxiv,  # noqa: E402,F401
                      from_crossref, plain_text)
from taxonomy import PRIMARY_CATEGORIES, SUBTHEMES, SUBTHEME_NAMES  # noqa: E402
import query  # noqa: E402

# The survey's literature search closed on this day (Appendix A); "since the
# survey" means published after it.
SURVEY_SEARCH_CLOSED = date(2025, 12, 24)

DEFAULT_SOURCES = ("arxiv", "crossref", "openalex")
DEFAULT_MAX_PAPERS = 15
MAX_PAPERS = 40
MAX_QUERIES = 8               # more only when more sub-themes than that are chosen: one each
QUERY_WORDS = 4               # arXiv requires every word of a query, so longer ones find nothing there
PER_QUERY = 25                # results asked of each index for each query
SCREEN_FACTOR = 3             # at most this many classifications per paper asked for
FIT_READS_FACTOR = 8          # "is it about the request?" is a short question: this many per paper asked for,
FIT_READS_MIN = 40            # and at least this many
OFF_REQUEST_LISTED = 30       # papers set aside as not about the request that are still shown
ABSTRACT_LOOKUPS = 40         # missing abstracts looked up by DOI in one run
DEFAULT_WINDOW_MONTHS = 12

FACT_FIELDS = ("title", "authors", "year", "publication_date", "date_source", "abstract",
               "paper", "doi", "arxiv_id")

# How a person would search for each sub-theme, in at most four words (arXiv
# requires every word of a query). Used as they are when no model is
# available; the first of each also guarantees that a sub-theme chosen without
# a request is searched. These are retrieval phrases, not taxonomy: a test
# keeps the keys in step with src/taxonomy.py.
SEED_QUERIES: dict[str, list[str]] = {
    "Generative Design and Design Space Exploration": [
        "floor plan generation", "generative architectural design", "building layout generation diffusion"],
    "Parametric, Computational and Algorithmic Design": [
        "parametric design machine learning", "computational design optimization building"],
    "Environmental Performance-driven Design": [
        "performance-driven building design", "daylight optimization building design"],
    "Geometric 3D Reconstruction": [
        "indoor scene reconstruction", "building reconstruction Gaussian splatting", "indoor neural radiance fields"],
    "Floorplan Reconstruction and Parameterization": [
        "scan-to-BIM point cloud", "floor plan reconstruction", "building information model reconstruction"],
    "Predictive Analytics and Performance Optimization": [
        "building energy forecasting", "HVAC control reinforcement learning",
        "BIM predictive maintenance"],
    "Quality Control and Validation": [
        "automated compliance checking BIM", "BIM code checking LLM",
        "construction quality inspection vision"],
    "Digital Documentation and Archiving": [
        "heritage BIM", "cultural heritage digitization 3D", "historic building point cloud"],
    "Predictive Conservation and Risk Assessment": [
        "historic building damage detection", "historic structure health monitoring"],
    "Virtual Reality Experiences and Education": [
        "cultural heritage virtual reality", "museum augmented reality", "architectural education virtual reality"],
    "XRAI for Sustainable and Circular Built Environment": [
        "embodied carbon building prediction", "circular construction material reuse",
        "building life cycle assessment"],
    "Smart Building Systems and IoT Integration": [
        "smart building digital twin", "building automation machine learning"],
    "XRAI for Collaborative and Inclusive AEC Workflows": [
        "virtual reality design review", "augmented reality construction BIM",
        "immersive collaborative building design"],
    "Occupant Behavior Analysis and Space Optimization": [
        "occupant behavior modeling building", "occupancy prediction building", "indoor space utilization"],
    "Experience-Centered Sustainable Real Estate Valuation and Economics": [
        "property valuation machine learning", "house price prediction images", "virtual property tour"],
}

_STOPWORDS = frozenset("""
a about after all an and any are as at based be been before between both but by can do does for from get
had has have how in into is it its last latest like me more most my new newest of on or our over paper papers
past please preprint preprints published recent recently research show since some study studies than that
the their them there these this those to under use used using via was we were what when where which who
with within work works year years month months week weeks day days find search look looking want need
""".split())

_TOKEN = re.compile(r"[a-z0-9]+")


class BulkError(Exception):
    """The request cannot be run as given; the message is for the person who made it."""


# --------------------------------------------------------------------------
# the publication window
# --------------------------------------------------------------------------

_NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                 "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
                 "few": 3, "couple of": 2, "a few": 3, "a couple of": 2}
_MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
_MONTHS.update({name.lower(): i for i, name in enumerate(calendar.month_abbr) if name})
_MONTH_RE = "|".join(sorted(_MONTHS, key=len, reverse=True))
_YEAR = r"(?:19|20)\d{2}"
_ISO = rf"{_YEAR}-\d{{2}}(?:-\d{{2}})?"
_TO = r"(?:-|–|—|to|and|until|through)"
# A year older than this in a request is its subject (a 1970s housing block),
# not the time to search.
_OLDEST_WINDOW_YEARS = 25

_RELATIVE = re.compile(
    rf"\b(?:in\s+|over\s+|from\s+|during\s+)?(?:the\s+)?(?:last|past|previous)\s+"
    rf"(?:(\d{{1,3}}|{'|'.join(sorted(_NUMBER_WORDS, key=len, reverse=True))})\s+)?(day|week|month|year|decade)s?\b", re.I)
_SINCE_SURVEY = re.compile(r"\b(?:since|after)\s+(?:the\s+)?survey\b", re.I)
_ISO_RANGE = re.compile(rf"\b(?:from\s+|between\s+)?({_ISO})\s*{_TO}\s*({_ISO})(?![\d-])", re.I)
_MONTH_RANGE = re.compile(
    rf"\b(?:from|between)\s+({_MONTH_RE})\.?\s+({_YEAR})\s+{_TO}\s+({_MONTH_RE})\.?\s+({_YEAR})\b", re.I)
_RANGE = re.compile(rf"(?<![\d-])(?:from\s+|between\s+)?({_YEAR})\s*{_TO}\s*({_YEAR})(?![\d-])", re.I)
_BEFORE = re.compile(rf"\b(before|prior\s+to|until|up\s+to)\s+(?:({_MONTH_RE})\.?\s+)?({_YEAR})(?![\d-])", re.I)
_SINCE = re.compile(
    rf"\b(since|after|from|starting)\s+"
    rf"(?:({_YEAR})-(\d{{2}})(?:-(\d{{2}}))?|(?:({_MONTH_RE})\.?\s+)?({_YEAR}))(?![\d-])", re.I)
_IN_YEAR = re.compile(rf"\b(?:in|during)\s+({_YEAR})\b", re.I)
_THIS = re.compile(r"\bthis\s+(year|month)\b", re.I)


def _months_before(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 - months
    year, month = divmod(index, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def _iso_bounds(text: str) -> tuple[date, date]:
    """The first and the last day an ISO date or month ('2026-03') stands for."""
    parts = [int(x) for x in text.split("-")]
    if len(parts) == 3:
        return date(*parts), date(*parts)
    return date(parts[0], parts[1], 1), date(parts[0], parts[1], calendar.monthrange(parts[0], parts[1])[1])


def parse_window(text: str, today: date | None = None) -> tuple[date, date, str] | None:
    """A publication window written into a request: (first day, last day, the words that said so).

    "last 6 months", "past year", "since March 2026", "since 2026-03-01",
    "from 2024 to 2025", "from 2026-01-01 to 2026-06-30", "between March and
    June 2026" style ranges, "2024-2026", "in 2026", "before 2024", "this
    year", "since the survey". Anything else is None, and the caller picks a
    default. A year far in the past ("housing built from 1950 to 1970") is the
    request's subject and is left alone.
    """
    today = today or date.today()
    text = str(text or "")
    recent = lambda year: today.year - _OLDEST_WINDOW_YEARS <= int(year) <= today.year  # noqa: E731

    def clip(first: date, last: date, phrase: str):
        last = min(last, today)
        return (first, last, " ".join(phrase.split())) if first <= last else None

    m = _RELATIVE.search(text)
    if m:
        number = (m.group(1) or "one").lower()
        n = int(number) if number.isdigit() else _NUMBER_WORDS.get(" ".join(number.split()), 1)
        unit = m.group(2).lower()
        if unit == "day":
            first = today - timedelta(days=n)
        elif unit == "week":
            first = today - timedelta(weeks=n)
        else:
            first = _months_before(today, n * {"month": 1, "year": 12, "decade": 120}[unit])
        return clip(first, today, m.group(0))
    m = _SINCE_SURVEY.search(text)
    if m:
        return clip(SURVEY_SEARCH_CLOSED + timedelta(days=1), today, m.group(0))
    try:
        m = _ISO_RANGE.search(text)
        if m:
            return clip(_iso_bounds(m.group(1))[0], _iso_bounds(m.group(2))[1], m.group(0))
        m = _MONTH_RANGE.search(text)
        if m and recent(m.group(2)):
            end_year, end_month = int(m.group(4)), _MONTHS[m.group(3).lower()]
            return clip(date(int(m.group(2)), _MONTHS[m.group(1).lower()], 1),
                        date(end_year, end_month, calendar.monthrange(end_year, end_month)[1]), m.group(0))
        m = _RANGE.search(text)
        if m and int(m.group(1)) <= int(m.group(2)) and recent(m.group(1)):
            return clip(date(int(m.group(1)), 1, 1), date(int(m.group(2)), 12, 31), m.group(0))
        m = _BEFORE.search(text)
        if m and recent(m.group(3)):
            year, month = int(m.group(3)), _MONTHS[m.group(2).lower()] if m.group(2) else 0
            if m.group(1).lower().startswith(("before", "prior")):
                last = date(year, month or 1, 1) - timedelta(days=1)
            else:
                last = date(year, month or 12, calendar.monthrange(year, month or 12)[1])
            return clip(date(last.year - 9, 1, 1), last, m.group(0))
        m = _SINCE.search(text)
        if m and recent(m.group(2) or m.group(6)):
            if m.group(2):
                first = date(int(m.group(2)), int(m.group(3)), int(m.group(4) or 1))
            elif m.group(5):
                first = date(int(m.group(6)), _MONTHS[m.group(5).lower()], 1)
            else:               # a bare year: "after 2025" starts with 2026, "since 2025" with 2025
                first = date(int(m.group(6)) + (1 if m.group(1).lower() == "after" else 0), 1, 1)
            return clip(first, today, m.group(0))
    except ValueError:
        return None             # a date that does not exist
    m = _IN_YEAR.search(text)
    if m and recent(m.group(1)):
        return clip(date(int(m.group(1)), 1, 1), date(int(m.group(1)), 12, 31), m.group(0))
    m = _THIS.search(text)
    if m:
        first = date(today.year, 1, 1) if m.group(1).lower() == "year" else today.replace(day=1)
        return clip(first, today, m.group(0))
    return None


def _iso_day(value, label: str) -> date | None:
    value = str(value or "").strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        raise BulkError(f"'{value}' is not a date for '{label}': use YYYY-MM-DD")


def resolve_window(prompt: str = "", date_from: str = "", date_to: str = "", today: date | None = None) -> dict:
    """The window to search: the dates given, else the one in the request, else the last year."""
    today = today or date.today()
    first, last = _iso_day(date_from, "from"), _iso_day(date_to, "to")
    if first or last:
        last = min(last or today, today)
        first = first or _months_before(last, DEFAULT_WINDOW_MONTHS)
        if first > last:
            raise BulkError(f"the window is empty: it starts on {first} and ends on {last}")
        return {"from": first.isoformat(), "to": last.isoformat(), "source": "form", "phrase": ""}
    parsed = parse_window(prompt, today)
    if parsed:
        return {"from": parsed[0].isoformat(), "to": parsed[1].isoformat(), "source": "prompt", "phrase": parsed[2]}
    return {"from": _months_before(today, DEFAULT_WINDOW_MONTHS).isoformat(), "to": today.isoformat(),
            "source": "default", "phrase": ""}


# --------------------------------------------------------------------------
# the plan: search queries
# --------------------------------------------------------------------------

# Words too short for the general rule (three letters) that still carry a
# request: "3D reconstruction", "AR training", "QA/QC".
_SHORT_WORDS = frozenset("ai ar vr mr xr ml dl qa qc 2d 3d 4d 5d 6d".split())


def clean_query(text, max_words: int = 6) -> str:
    """One query as plain keywords: no quotes, operators or years."""
    text = re.sub(r"[\"'“”‘’()\[\]{}:;,]", " ", str(text or ""))
    text = re.sub(r"\b(?:AND|OR|NOT)\b", " ", text)
    text = re.sub(rf"\b{_YEAR}\b", " ", text)
    return " ".join(text.split()[:max_words])


def clean_queries(queries, limit: int = MAX_QUERIES, *, max_words: int = 6, min_words: int = 2,
                  overlap: float = 1.0) -> list[str]:
    """Usable, distinct queries.

    The same words in another order count once. With `overlap` below 1, a
    query that shares that share of its words (or more) with an earlier one is
    dropped too: six permutations of the same seven words are one search.
    """
    seen: list[frozenset] = []
    out = []
    for q in queries if isinstance(queries, (list, tuple)) else []:
        q = clean_query(q, max_words)
        words = frozenset(_TOKEN.findall(q.lower()))
        if len(q.split()) < min_words or not words:
            continue
        if any(words == s or len(words & s) / len(words | s) >= overlap for s in seen):
            continue
        seen.append(words)
        out.append(q)
    return out[:limit]


def keywords(*texts: str) -> set[str]:
    """The words that carry a request's meaning, lowercased."""
    return {w for text in texts for w in _TOKEN.findall(str(text or "").lower())
            if (len(w) >= 3 or w in _SHORT_WORDS) and w not in _STOPWORDS and not w.isdigit()}


def request_query(prompt: str, *, short_only: bool = False) -> str:
    """The request's own words as one query. With `short_only`, only if it is brief enough to be one."""
    words = [w for w in re.findall(r"[A-Za-z0-9][\w-]*", prompt) if keywords(w) or (len(w) == 2 and w.isupper())]
    if not words or (short_only and len(words) > QUERY_WORDS + 2):
        return ""
    return " ".join(words[:QUERY_WORDS])


def seed_queries(subthemes, prompt: str = "", limit: int = MAX_QUERIES) -> list[str]:
    """Queries without a model: the request's own words, then each sub-theme's phrases in turn."""
    out = [request_query(prompt)]
    lists = [SEED_QUERIES[s] for s in subthemes if s in SEED_QUERIES]
    for i in range(max((len(x) for x in lists), default=0)):
        out += [x[i] for x in lists if i < len(x)]
    return clean_queries(out, limit, min_words=1)


def query_budget(subthemes) -> int:
    """How many queries a run may send: eight, or one for each sub-theme chosen if that is more."""
    return max(MAX_QUERIES, min(len(list(subthemes)), len(SUBTHEMES)))


def plan_queries(prompt: str, subthemes, *, use_model: bool = True, limit: int | None = None) -> tuple[list[str], str]:
    """(queries, who wrote them: 'model' or 'built-in')."""
    subthemes = list(subthemes)
    limit = limit or query_budget(subthemes)
    fallback = seed_queries(subthemes, prompt, limit)
    if not use_model:
        return fallback, "built-in"
    from llm import complete_json
    wanted = [s for s in SUBTHEMES if s["name"] in set(subthemes)]
    # No example subjects or techniques in this text: whatever is listed here
    # comes back in the queries, whether or not the request mentions it.
    system = (
        "You plan literature searches for XRAI4AEC, a curated database of research on extended reality and "
        "artificial intelligence for architecture, engineering and construction.\n"
        "Turn the request into search queries for arXiv and Crossref.\n"
        f"- Write 6 to {limit} queries of 2 to {QUERY_WORDS} words each, as a researcher types them into a paper "
        "search engine. No quotes, no boolean operators, no years, no filler words.\n"
        "- Every query combines the request's own subject with its own technique, data or task. Do not add a "
        "subject, technology or application that the request does not mention.\n"
        "- The queries must differ in wording, not in word order: replace terms with the synonyms, spelled-out "
        "forms or abbreviations that researchers use for the same thing.\n"
        "- Cover each part of the request with at least one query.\n"
        "- If the request names no building, room, site or other built-environment subject, put the word "
        "building in every query.\n"
        "- Sub-themes listed after a request only say where it sits in the survey: do not write queries about "
        "the rest of a sub-theme. With no request, write at least one query for every sub-theme listed.\n"
        f"Answer with JSON: {{\"queries\": [...]}} holding 6 to {limit} queries."
    )
    lines = [f"Request: {prompt.strip() or '(none: cover the sub-themes below)'}"]
    if wanted:
        lines.append("\nSub-themes of the survey" + (" (context only):" if prompt.strip() else " to cover:"))
        for s in wanted:
            lines.append(f"- {s['section']} {s['name']}"
                         + ("" if prompt.strip() else f" (for example: {'; '.join(SEED_QUERIES[s['name']])})"))
    schema = {"type": "object", "required": ["queries"],
              "properties": {"queries": {"type": "array", "items": {"type": "string"}, "minItems": 4, "maxItems": limit}}}
    try:
        got = complete_json(system, "\n".join(lines), schema, timeout=180)
    except Exception:           # no model, a timeout, an answer that is not what was asked for
        return fallback, "built-in"
    written = got.get("queries") if isinstance(got, dict) else None
    planned = clean_queries(written, limit, max_words=QUERY_WORDS, overlap=0.6)
    if len(planned) < 2:
        return fallback, "built-in"
    if prompt.strip():
        # A request that is itself a handful of keywords is a query worth sending as typed.
        planned = clean_queries([*planned, request_query(prompt, short_only=True)], limit, min_words=1)
    else:
        # Sub-themes only: each one is searched, whatever the model chose to write about.
        planned = clean_queries([SEED_QUERIES[s["name"]][0] for s in wanted] + planned, limit)
    return planned, "model"


# --------------------------------------------------------------------------
# the indexes
# --------------------------------------------------------------------------
# Each takes (query, first day, last day, limit) and returns candidates: the
# entry's fact fields, plus `provenance` (field -> origin), `venue`, `note`
# and `preprint`.

_ARXIV_CLIENT = None
_ARXIV_LOCK = threading.Lock()
# arXiv's "all:" search covers every field of every discipline, so a query
# about building energy ratings also finds particle physics. The disciplines
# this database draws on:
_ARXIV_FIELDS = ("cs.", "eess.", "stat.", "econ.", "q-fin.", "math.OC", "physics.soc-ph")
# Preprint servers whose DOIs look like any other. arXiv's own are handled by id.
_PREPRINT_DOIS = ("10.2139/ssrn.", "10.21203/rs.", "10.5281/zenodo.", "10.20944/preprints", "10.36227/techrxiv",
                  "10.31219/osf.io", "10.1101/", "10.48550/", "10.31224/", "10.32388/")


def arxiv_words(q: str) -> list[str]:
    """The words arXiv is asked for: those that carry meaning, short technical ones included."""
    words = re.findall(r"[\w-]+", q)
    return [w for w in words if keywords(w) or (len(w) == 2 and (w.isupper() or any(ch.isdigit() for ch in w)))] or words


# Words a query loses first when it found nothing: they describe how a paper
# is written, not what it is about.
_GENERIC_WORDS = frozenset("""model models modeling modelling method methods approach approaches framework frameworks
system systems analysis based using automated automatic novel data study review application applications""".split())


def relaxed(words: list[str]) -> list[str]:
    """The query with one word fewer, for a second try.

    A generic word goes first ("modeling"); failing that, the last word that
    does not tie the query to buildings. The word that does is never dropped.
    """
    if len(words) < 3:
        return []
    generic = [i for i, w in enumerate(words) if w.lower() in _GENERIC_WORDS]
    loose = [i for i, w in enumerate(words) if not BUILDING_TERMS.search(w)]
    drop = generic[-1] if generic else loose[-1] if loose and len(loose) < len(words) else len(words) - 1
    return words[:drop] + words[drop + 1:]


def search_arxiv(q: str, first: date, last: date, limit: int = PER_QUERY) -> list[dict]:
    import arxiv
    global _ARXIV_CLIENT
    # arXiv's parser is unreliable with free text, so every word is required
    # on its own; a query with no hits is tried once more with a word less.
    words = arxiv_words(q)
    window = f"submittedDate:[{first:%Y%m%d}0000 TO {last:%Y%m%d}2359]"
    rows: list = []
    with _ARXIV_LOCK:       # one client, so its three-second courtesy delay holds across queries
        if _ARXIV_CLIENT is None:
            # No retries inside the library: a refusal is reported once, not asked for three times.
            _ARXIV_CLIENT = arxiv_client(page_size=PER_QUERY, delay_seconds=3, num_retries=0)
        for attempt in (words, relaxed(words)):
            if not attempt:
                break
            terms = " AND ".join(f'all:"{w}"' for w in attempt)
            search = arxiv.Search(query=f"{terms} AND {window}", max_results=limit,
                                  sort_by=arxiv.SortCriterion.Relevance)
            rows = list(_ARXIV_CLIENT.results(search))
            if rows:
                break
    out = []
    for r in rows:
        entry = arxiv_entry(r)
        fields = [str(c) for c in getattr(r, "categories", None) or []]
        if not ARXIV_ID_RE.match(entry["arxiv_id"]) or (fields and not any(c.startswith(_ARXIV_FIELDS) for c in fields)):
            continue
        published = bool(r.journal_ref or (r.doi and not r.doi.lower().startswith("10.48550/")))
        out.append({**entry, "provenance": {k: "registry" for k in entry if k != "date_source"},
                    "venue": " ".join((r.journal_ref or "arXiv preprint").split()),
                    "note": " ".join((r.comment or "").split()), "preprint": not published})
    return out


# Seconds to leave between two requests to the same host. Crossref's public
# pool allows one search a second; the others are only being polite.
_PACE = {"api.crossref.org": 1.1, "api.openalex.org": 0.25}
_LAST_CALL: dict[str, float] = {}
_PACE_LOCK = threading.Lock()


def _wait_turn(host: str) -> None:
    with _PACE_LOCK:
        wait = _LAST_CALL.get(host, 0.0) + _PACE.get(host, 0.0) - time.monotonic()
        _LAST_CALL[host] = time.monotonic() + max(wait, 0.0)
    if wait > 0:
        time.sleep(wait)


def _get_json(url: str, params: dict, timeout: int = 30) -> dict:
    import requests
    from urllib.parse import urlsplit
    from bibtex_sync import USER_AGENT
    host = urlsplit(url).netloc
    for attempt in (1, 2):
        _wait_turn(host)
        resp = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        if resp.status_code != 429:
            break
        if attempt == 1:        # once more, after the pause the index asks for
            try:
                pause = float(resp.headers.get("Retry-After", 3))
            except ValueError:
                pause = 3.0
            time.sleep(min(max(pause, 1.0), 10.0))
    if resp.status_code == 429:
        raise BulkError("the index is rate-limiting requests (HTTP 429)")
    resp.raise_for_status()
    return resp.json()


def _until(last: date) -> date | None:
    """The upper bound to send to an index, or None for 'up to now'.

    Journals put articles online months before the issue they are dated to, so
    a paper that appeared last week can carry next January's date. A window
    that ends today therefore has no upper bound: it would hide the newest work.
    """
    return last if last < date.today() else None


def _is_english(language) -> bool:
    return not language or str(language).lower().startswith("en")


def search_crossref(q: str, first: date, last: date, limit: int = PER_QUERY) -> list[dict]:
    until = _until(last)
    data = _get_json("https://api.crossref.org/works", {
        "query.bibliographic": q, "rows": limit,
        "filter": f"from-pub-date:{first.isoformat()},"
                  + (f"until-pub-date:{until.isoformat()}," if until else "")
                  + "type:journal-article,type:proceedings-article",
        "select": "DOI,title,author,abstract,published,issued,URL,container-title,type,language",
    })
    out = []
    for w in (data.get("message") or {}).get("items") or []:
        if not _is_english(w.get("language")):
            continue
        entry = {k: v for k, v in crossref_entry(w).items() if v}
        out.append({**entry, "provenance": {k: "registry" for k in entry if k != "date_source"},
                    "venue": plain_text(((w.get("container-title") or [""]) + [""])[0]), "note": "",
                    "preprint": str(entry.get("doi", "")).startswith(_PREPRINT_DOIS)})
    return out


def _openalex_params(extra: dict) -> dict:
    from registries import openalex_params
    return openalex_params(extra)


def _openalex_abstract(inverted) -> str:
    from registries import inverted_abstract
    return inverted_abstract(inverted)


def search_openalex(q: str, first: date, last: date, limit: int = PER_QUERY) -> list[dict]:
    until = _until(last)
    data = _get_json("https://api.openalex.org/works", _openalex_params({
        "search": q, "per-page": limit,
        "filter": f"from_publication_date:{first.isoformat()},"
                  + (f"to_publication_date:{until.isoformat()}," if until else "")
                  + "type:article|review|preprint",
        "select": "id,doi,display_name,publication_date,publication_year,authorships,"
                  "abstract_inverted_index,primary_location,type,language",
    }))
    out = []
    for w in data.get("results") or []:
        if not _is_english(w.get("language")):
            continue
        location = w.get("primary_location") or {}
        source = location.get("source") or {}
        doi = str(w.get("doi") or "").lower().removeprefix("https://doi.org/")
        arxiv_id = ""
        m = re.match(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})", doi) or \
            re.search(r"arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5})", str(location.get("landing_page_url") or ""))
        if m:
            arxiv_id, doi = m.group(1), ""
        if not (doi or arxiv_id):
            continue        # nothing to check the record against
        day = str(w.get("publication_date") or "")
        entry = {
            "title": plain_text(w.get("display_name")),
            "authors": ", ".join(plain_text((a.get("author") or {}).get("display_name"))
                                 for a in w.get("authorships") or [] if (a.get("author") or {}).get("display_name")),
            "year": str(w.get("publication_year") or day[:4] or ""),
            "publication_date": day, "date_source": "manual" if day else "",
            "abstract": _openalex_abstract(w.get("abstract_inverted_index")),
            "paper": f"https://arxiv.org/pdf/{arxiv_id}.pdf" if arxiv_id else f"https://doi.org/{doi}",
            "doi": doi, "arxiv_id": arxiv_id,
        }
        entry = {k: v for k, v in entry.items() if v}
        out.append({**entry, "provenance": {k: "index" for k in entry if k != "date_source"},
                    "venue": plain_text(source.get("display_name")), "note": "",
                    "preprint": bool(arxiv_id) or w.get("type") == "preprint" or source.get("type") == "repository"
                                or doi.startswith(_PREPRINT_DOIS)})
    return out


def registry_abstract_for(doi: str) -> str:
    """The abstract OpenAlex, Semantic Scholar or Elsevier holds for a DOI, or ''."""
    from registries import find_abstract
    return find_abstract(doi=doi)[0]


SOURCES = {"arxiv": search_arxiv, "crossref": search_crossref, "openalex": search_openalex}
SOURCE_LABELS = {"arxiv": "arXiv", "crossref": "Crossref", "openalex": "OpenAlex"}
_SOURCE_RANK = {"arxiv": 0, "crossref": 1, "openalex": 2}


def search_all(queries, first: date, last: date, sources, report, should_stop) -> list[dict]:
    """Every query against every index, one thread per index so each keeps its own pace."""
    def work(name: str) -> list[dict]:
        label = SOURCE_LABELS.get(name, name)
        found, failures = [], 0
        for q in queries:
            if should_stop():
                break
            try:
                rows = SOURCES[name](q, first, last, PER_QUERY)
            except Exception as exc:
                if getattr(exc, "status", None) in (401, 403):
                    # A block on this address, not a bad query: asking again only prolongs it.
                    report("log", message=f"{label} is refusing requests from this address for now (HTTP "
                                          f"{exc.status}). That usually passes within a day; it was skipped.")
                    break
                failures += 1
                report("log", message=f"{label}: '{q}' failed ({_brief(exc)})")
                if failures >= 2:
                    report("log", message=f"{label}: not answering, skipped for the rest")
                    break
                continue
            for row in rows:
                row["found_by"] = [{"source": name, "query": q}]
            found += rows
            report("log", message=f"{label}: {len(rows)} for '{q}'")
        return found

    names = [s for s in sources if s in SOURCES]
    with ThreadPoolExecutor(max_workers=max(1, len(names))) as pool:
        return [row for rows in pool.map(work, names) for row in rows]


def _brief(exc: Exception) -> str:
    text = " ".join(str(exc).split())
    return (text[:140] + "…") if len(text) > 140 else text or type(exc).__name__


# --------------------------------------------------------------------------
# merge, rank
# --------------------------------------------------------------------------

# A normalised title shorter than this ("bim", "digitaltwins", "editorial")
# does not identify a paper.
_MIN_TITLE_KEY = 20


def candidate_keys(c: dict) -> list[str]:
    keys = []
    if c.get("arxiv_id"):
        keys.append(f"arxiv:{c['arxiv_id']}")
    if c.get("doi"):
        keys.append(f"doi:{str(c['doi']).lower()}")
    if normalize_title(c.get("title")):
        keys.append(f"title:{normalize_title(c['title'])}")
    return keys


def _surname(c: dict) -> str:
    first = re.split(r"[,;]|\s+and\s+", str(c.get("authors") or "").strip(), maxsplit=1)[0].split()
    return slug(first[-1]) if first else ""


def _mostly_latin(title: str) -> bool:
    letters = [ch for ch in title if ch.isalpha()]
    return not letters or sum(unicodedata.name(ch, "").startswith("LATIN") for ch in letters) / len(letters) >= 0.7


def _same_work(a: dict, b: dict) -> bool:
    """Do two records with the same title describe one paper? Not if their ids or first authors disagree."""
    for field in ("doi", "arxiv_id"):
        if a.get(field) and b.get(field) and str(a[field]).lower() != str(b[field]).lower():
            return False
    return bool(_surname(a)) and _surname(a) == _surname(b)


def merge_candidates(rows: list[dict]) -> list[dict]:
    """One candidate per paper.

    Records are the same paper when they share a DOI or an arXiv id, or a
    title of some length together with the first author. The record from the
    most authoritative index is kept (arXiv, then Crossref, then OpenAlex) and
    completed from the others: a missing abstract, and for a preprint that has
    since been published, the journal's DOI, venue and date.
    """
    rows = [r for r in rows if r.get("title") and r.get("authors") and re.fullmatch(r"\d{4}", str(r.get("year") or ""))
            and _mostly_latin(r["title"])]
    rows.sort(key=lambda r: _SOURCE_RANK.get(r["found_by"][0]["source"], 9))
    by_id: dict[str, dict] = {}
    by_title: dict[str, dict] = {}
    merged: list[dict] = []
    for row in rows:
        ids = [k for k in candidate_keys(row) if not k.startswith("title:")]
        title = normalize_title(row["title"])
        kept = next((by_id[k] for k in ids if k in by_id), None)
        by_title_only = False
        if kept is None and len(title) >= _MIN_TITLE_KEY and title in by_title and _same_work(by_title[title], row):
            kept, by_title_only = by_title[title], True
        if kept is None:
            kept = {**row, "provenance": dict(row.get("provenance") or {}), "found_by": list(row["found_by"])}
            kept["key"] = (ids or [f"title:{title}"])[0]
            merged.append(kept)
            if len(title) >= _MIN_TITLE_KEY:
                by_title.setdefault(title, kept)
        else:
            _complete(kept, row, by_title_only)
        for k in ids:
            by_id.setdefault(k, kept)
    return merged


def _complete(kept: dict, row: dict, by_title_only: bool) -> None:
    """Take from another record of the same paper what the kept one lacks."""
    theirs = row.get("provenance") or {}
    kept["found_by"] += [f for f in row["found_by"] if f not in kept["found_by"]]
    took = False
    if not kept.get("abstract") and row.get("abstract"):
        kept["abstract"] = row["abstract"]
        kept["provenance"]["abstract"] = theirs.get("abstract", "index")
        took = True
    if (kept.get("preprint") and kept.get("arxiv_id") and not kept.get("doi") and row.get("doi")
            and not row.get("preprint") and theirs.get("doi") == "registry"):
        # The preprint has been published. The database keeps the arXiv PDF as
        # the link and the arXiv id, and cites the version of record.
        for field in ("doi", "year", "publication_date", "date_source"):
            if row.get(field):
                kept[field] = row[field]
                if field != "date_source":
                    kept["provenance"][field] = "registry"
            elif field in ("publication_date", "date_source"):
                kept.pop(field, None)       # no full date in the registry: not arXiv's next to the journal's year
                kept["provenance"].pop(field, None)
        kept["venue"], kept["preprint"] = row.get("venue") or kept.get("venue", ""), False
        took = True
    if took and by_title_only:
        kept["joined_by_title"] = True


_SPELLING = {"modelling": "modeling", "behaviour": "behavior", "behavioural": "behavioral", "colour": "color",
             "centre": "center", "labelling": "labeling", "analyse": "analyze", "optimise": "optimize"}


def _stem(word: str) -> str:
    """Enough to match 'buildings' with 'building' and 'modelling' with 'modeling'; nothing cleverer."""
    word = _SPELLING.get(word, word)
    word = re.sub(r"isation(s?)$", r"ization\1", word)
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def _stems(text) -> set[str]:
    return {_stem(w) for w in _TOKEN.findall(str(text or "").lower())}


def relevance(c: dict, wanted_words: set[str]) -> float:
    """How well a candidate matches the request: its words in the title count double."""
    wanted = {_stem(w) for w in wanted_words}
    title, abstract = _stems(c.get("title")), _stems(c.get("abstract"))
    hits = sum(2 if w in title else 1 if w in abstract else 0 for w in wanted)
    score = 10.0 * hits / max(1, len(wanted))
    if looks_in_scope(c.get("title", ""), c.get("abstract", "")):
        score += 3
    return round(score, 2)


# --------------------------------------------------------------------------
# screen
# --------------------------------------------------------------------------

FIT_SCHEMA = {"type": "object", "required": ["fits", "why"],
              "properties": {"fits": {"type": "boolean"}, "why": {"type": "string"}}}


def fits_request(request: str, entry: dict) -> tuple[bool, str]:
    """Is this paper about what was asked for? The model's answer and its one-line reason.

    The classifier judges scope and sub-theme from the paper alone; without
    this question a request in words would only steer the search, and any
    in-scope paper the search happened to return would count as a hit.
    """
    from llm import complete_json
    system = (
        "You screen search results for a curated research database. You get a request and one paper (title and "
        "abstract). Decide whether the paper is about what the request asks for. fits is true only when the "
        "paper's main subject matches the request's specific topic and, where the request names one, its "
        "specific technique, data or setting. A paper that merely shares the broad field or a few keywords does "
        "not fit. When the request lists several topics joined by 'and' or 'or', a paper about any one of them "
        "fits. "
        'Answer with JSON: {"fits": true or false, "why": "one short sentence"}.'
    )
    got = complete_json(system, f"Request: {request}\n\nTitle: {entry.get('title', '')}\n"
                                f"Abstract: {' '.join(str(entry.get('abstract', '')).split())}", FIT_SCHEMA, timeout=120)
    return bool(got.get("fits")), " ".join(str(got.get("why") or "").split())


def wanted_subthemes(themes, subthemes) -> set[str]:
    themes = set(themes or [])
    return set(subthemes or []) | {s["name"] for s in SUBTHEMES if s["theme"] in themes}


def judge(suggestion: dict, themes, subthemes) -> tuple[str, str]:
    """('match' | 'other-theme' | 'out-of-scope' | 'unscreened', why)."""
    if not suggestion.get("in_scope"):
        return "out-of-scope", suggestion.get("scope_reason") or "the model judged it out of scope"
    if not suggestion.get("primary_category") or not suggestion.get("subthemes"):
        return "unscreened", "the model's labels were not in the taxonomy: classify it yourself"
    wanted = wanted_subthemes(themes, subthemes)
    if not wanted:
        return "match", suggestion.get("scope_reason") or ""
    if suggestion["primary_category"] in set(themes or []) or wanted & set(suggestion["subthemes"]):
        return "match", suggestion.get("scope_reason") or ""
    return "other-theme", ("in scope, but classified under " + "; ".join(suggestion["subthemes"])
                           + ", outside what you asked for")


def registry_facts(c: dict) -> tuple[dict, dict, list[str]]:
    """(facts, provenance, warnings) for a candidate, upgraded to registry data where it is not already."""
    facts = {k: c[k] for k in FACT_FIELDS if c.get(k)}
    provenance = dict(c.get("provenance") or {})
    warnings: list[str] = []
    # An abstract borrowed from the index does not put the record's other facts in doubt.
    unconfirmed = [k for k, origin in provenance.items() if origin == "index" and k != "abstract"]
    if unconfirmed:
        try:
            if c.get("arxiv_id"):
                fresh = from_arxiv(c["arxiv_id"])
            else:
                _wait_turn("api.crossref.org")
                fresh = from_crossref(c["doi"])
        except Exception as exc:
            warnings.append(f"No registry confirmed this record ({_brief(exc)}): its {', '.join(unconfirmed)} come "
                            f"from the OpenAlex index. Check them against the paper.")
        else:
            for k in FACT_FIELDS:
                if fresh.get(k):
                    facts[k] = fresh[k]
                    if k != "date_source":
                        provenance[k] = "registry"
            if not fresh.get("publication_date"):
                # The registry has no full date: do not keep the index's next to the registry's year.
                for k in ("publication_date", "date_source"):
                    facts.pop(k, None)
                provenance.pop("publication_date", None)
    return facts, provenance, warnings


def screen(c: dict, papers: list[dict], taken: set[str], themes, subthemes, *, use_model: bool,
           lookup_abstract: bool = False, request: str = "") -> dict:
    """One candidate as a draft: facts with their origin, and the model's verdict and classification.

    With a `request`, the model is first asked whether the paper is about it;
    only a paper that is gets classified. The private keys '_asked' and
    '_failed' tell the caller whether the model was used and whether it answered.
    """
    facts, provenance, warnings = registry_facts(c)
    if not facts.get("abstract") and lookup_abstract and facts.get("doi"):
        found = registry_abstract_for(facts["doi"])
        if found:
            facts["abstract"], provenance["abstract"] = found, "index"
    if facts.get("doi") and not DOI_RE.match(facts["doi"]):
        warnings.append(f"The DOI '{facts['doi']}' looks malformed: check it.")
    entry = {"id": derive_id(facts, taken) or "", **facts, "added_date": now_stamp()}
    preprint = bool(c.get("preprint")) or str(facts.get("doi", "")).startswith(_PREPRINT_DOIS)
    if preprint:
        warnings.append("Preprint: SCOPE.md asks preprints to show clear impact (accepted at a venue, widely "
                        "cited, or with released code or data). Check that before keeping it."
                        + (f" arXiv comment: {c['note']}" if c.get("note") else ""))
    if provenance.get("abstract") == "index":
        warnings.append("The abstract comes from the OpenAlex index, not the publisher: compare it with the paper.")
    if c.get("joined_by_title"):
        warnings.append("Completed from another index's record with the same title and first author (its DOI, date "
                        "or abstract): check that it is the same paper.")

    suggestion, verdict, reason = None, "unscreened", ""
    asked = failed = False
    if not entry.get("abstract"):
        reason = "no abstract in the indexes"
        warnings.append("No abstract found: paste it from the paper, then classify it.")
    elif not use_model:
        reason = "no model available: classify it yourself"
    else:
        asked = True
        fits, why = True, ""
        if request:
            try:
                fits, why = fits_request(request, entry)
            except Exception:       # no answer on this question: let the classification decide
                failed = True
        if not fits:
            verdict, reason = "off-request", why or "not about the request"
        else:
            from classify import suggest
            try:
                suggestion = suggest(entry, papers)
            except Exception as exc:        # the model is down, slow, or did not answer as asked
                failed = True
                reason = f"the model did not answer ({_brief(exc)})"
                warnings.append(f"No classification suggestion: {_brief(exc)}")
            else:
                failed = False
                verdict, reason = judge(suggestion, themes, subthemes)
    return {
        "key": c.get("key") or candidate_keys(c)[0],
        "entry": entry, "provenance": provenance, "duplicates": [], "warnings": warnings,
        "suggestion": suggestion, "verdict": verdict, "reason": reason,
        "venue": c.get("venue", ""), "note": c.get("note", ""), "preprint": preprint,
        "found_by": c.get("found_by", []), "score": c.get("score", 0.0),
        "_asked": asked, "_failed": failed,
    }


# --------------------------------------------------------------------------
# the whole run
# --------------------------------------------------------------------------

def run(prompt: str = "", *, themes=(), subthemes=(), date_from: str = "", date_to: str = "",
        max_papers: int = DEFAULT_MAX_PAPERS, sources=DEFAULT_SOURCES, queries=None,
        use_model: bool | None = None, papers: list[dict] | None = None,
        report=None, should_stop=None, today: date | None = None) -> dict:
    """Plan, search, merge, rank and screen. Returns {'plan', 'counts', 'items', 'stopped'}.

    `report(kind, **data)` is called as things happen ('stage', 'log', 'plan',
    'counts', 'item'); `should_stop()` is polled between network and model calls.
    """
    report = report or (lambda kind, **data: None)
    should_stop = should_stop or (lambda: False)
    prompt = " ".join(str(prompt or "").split())
    themes = [t for t in PRIMARY_CATEGORIES if t in set(themes or [])]
    subthemes = [s for s in SUBTHEME_NAMES if s in wanted_subthemes(themes, subthemes)]
    sources = [s for s in dict.fromkeys(sources or DEFAULT_SOURCES) if s in SOURCES]
    if not sources:
        raise BulkError(f"choose at least one index to search: {', '.join(SOURCES)}")
    try:
        max_papers = max(1, min(int(max_papers), MAX_PAPERS))
    except (TypeError, ValueError):
        raise BulkError("the number of papers must be a whole number")
    typed = [" ".join(str(q).split()) for q in queries or [] if str(q).strip()]
    own_queries = clean_queries(typed, limit=12, min_words=1)
    if typed and not own_queries:
        raise BulkError("None of your own queries can be searched: " + "; ".join(typed[:5])
                        + ". Write a few keywords per line.")
    if not (prompt or subthemes or own_queries):
        raise BulkError("Describe what to look for, or pick at least one sub-theme.")

    window = resolve_window(prompt, date_from, date_to, today)
    first, last = date.fromisoformat(window["from"]), date.fromisoformat(window["to"])

    # ---- plan
    report("stage", stage="plan", message="Writing the search queries...")
    from llm import settings, status
    if use_model is None:
        model = status()
        use_model = bool(model.get("available"))
        if not use_model:
            report("log", message=f"No language model ({model.get('hint') or model.get('model')}): "
                                  "using built-in queries, and the classification is left to you.")
    topic = " ".join(prompt.replace(window["phrase"], " ").split()) if window["phrase"] else prompt
    if own_queries:
        planned, origin = own_queries, "yours"
    else:
        planned, origin = plan_queries(topic, subthemes, use_model=use_model, limit=query_budget(subthemes))
    if not planned:
        raise BulkError("Could not turn that into search queries. Add a few keywords, or pick a sub-theme.")
    # Whether each paper is compared with the request itself, not just with the scope rules.
    ask_fit = bool(use_model and keywords(topic))
    plan = {"queries": planned, "queries_by": origin, "window": window, "sources": sources,
            "themes": themes, "subthemes": subthemes, "max_papers": max_papers,
            "model": settings()["model"] if use_model else None, "use_model": bool(use_model), "fit_check": ask_fit}
    report("plan", plan=plan)
    report("log", message=f"Window: {window['from']} to {window['to']}"
                          + {"prompt": f" (from “{window['phrase']}”)", "default": " (default: the last 12 months)",
                             "form": ""}[window["source"]])
    if window["source"] == "default" and re.search(rf"\b{_YEAR}\b", prompt):
        report("log", message="A year in the request was read as part of the topic, not as when to look. "
                              "Set the dates under Published if you meant a time span.")
    if len(own_queries) < len(typed):
        report("log", message=f"{len(typed) - len(own_queries)} of your queries were empty or repeated another and "
                              "were left out.")
    report("log", message=f"{len(planned)} queries ({origin}): " + " | ".join(planned))

    # ---- search
    counts = {"found": 0, "known": 0, "candidates": 0, "budget": 0, "screened": 0, "match": 0, "other-theme": 0,
              "out-of-scope": 0, "off-request": 0, "unscreened": 0, "not_screened": 0}
    if should_stop():
        return {"plan": plan, "counts": counts, "items": [], "stopped": True}
    report("stage", stage="search", message=f"Searching {', '.join(SOURCE_LABELS[s] for s in sources)}...")
    rows = search_all(planned, first, last, sources, report, should_stop)
    counts["found"] = len(rows)
    if should_stop():       # stopped mid-search: what came back says nothing about what exists
        report("counts", counts=dict(counts))
        return {"plan": plan, "counts": counts, "items": [], "stopped": True}

    # ---- merge, drop what is already in, rank
    papers = load_papers(fill_defaults=False) if papers is None else papers
    pool = []
    for c in merge_candidates(rows):
        if query.find_duplicates(title=c.get("title", ""), doi=c.get("doi", ""), arxiv_id=c.get("arxiv_id", ""),
                                 url=c.get("paper", ""), papers=papers):
            counts["known"] += 1
        else:
            pool.append(c)
    # Ranked by the request's own words; the planner's only stand in when there are none.
    wanted_words = keywords(topic) or keywords(*planned)
    for c in pool:
        c["score"] = relevance(c, wanted_words)
    pool.sort(key=lambda c: -c["score"])
    counts["candidates"] = len(pool)
    # The request question is short, so many candidates can be asked it; the
    # full classification is long, so it is rationed per paper wanted.
    reads = max(FIT_READS_MIN, max_papers * FIT_READS_FACTOR) if ask_fit else max_papers * SCREEN_FACTOR
    counts["budget"] = min(len(pool), reads) if use_model else len(pool)
    report("counts", counts=dict(counts))
    report("log", message=f"{counts['found']} results, {len(pool)} new candidates after merging "
                          f"({counts['known']} already in the database).")

    # ---- screen
    report("stage", stage="screen",
           message="Reading abstracts and classifying..." if use_model else "Screening by keywords...")
    taken = {p["id"] for p in papers}
    items: list[dict] = []
    model_reads = classified = model_failures = 0
    lookups_left = ABSTRACT_LOOKUPS
    stopped = False
    for position, c in enumerate(pool):
        if should_stop():
            stopped = True
            break
        if use_model and (counts["match"] >= max_papers or model_reads >= counts["budget"]
                          or classified >= max_papers * SCREEN_FACTOR):
            break
        if not use_model and counts["unscreened"] >= max_papers:
            break
        # Without an abstract (or a model) there is only the wording to go by:
        # such a candidate is listed if its words suggest the field, up to the
        # number of papers asked for, and costs no model call. A missing
        # abstract is first looked up by DOI, which costs nothing.
        lookup = not c.get("abstract") and bool(c.get("doi")) and lookups_left > 0
        classifiable = use_model and bool(c.get("abstract") or lookup)
        if not classifiable and (counts["unscreened"] >= max_papers
                                 or not looks_in_scope(c.get("title", ""), c.get("abstract", ""))):
            continue
        lookups_left -= lookup
        item = screen(c, papers, taken, themes, subthemes, use_model=use_model, lookup_abstract=lookup,
                      request=topic if ask_fit else "")
        asked, failed = item.pop("_asked"), item.pop("_failed")
        entry = item["entry"]
        if asked:
            model_reads += 1
            classified += item["verdict"] != "off-request"
            model_failures = model_failures + 1 if failed and item["suggestion"] is None else 0
            if model_failures >= 2:
                use_model = False
                report("log", message="The model stopped answering: the rest is screened by keywords only.")
        counts["screened"] = model_reads
        if item["verdict"] == "unscreened" and (counts["unscreened"] >= max_papers
                                                or not looks_in_scope(entry.get("title", ""), entry.get("abstract", ""))):
            continue
        counts[item["verdict"]] += 1
        if item["verdict"] == "off-request" and counts["off-request"] > OFF_REQUEST_LISTED:
            report("counts", counts=dict(counts))       # counted, but the list would only get longer
            continue
        if entry["id"]:
            taken.add(entry["id"])
        items.append(item)
        report("item", item=item)
        report("counts", counts=dict(counts))
    else:
        position = len(pool)
    stopped = stopped or should_stop()
    counts["screened"] = model_reads
    counts["not_screened"] = len(pool) - position if pool else 0
    report("counts", counts=dict(counts))
    summary = (f"{counts['match']} fit" if plan["use_model"] else f"{counts['unscreened']} candidates")
    report("log", message=f"{'Stopped' if stopped else 'Done'}: {summary}; "
                          + (f"{counts['off-request']} read and set aside as not about the request; "
                             if counts["off-request"] else "")
                          + f"{counts['other-theme']} in scope under other sub-themes, "
                          f"{counts['out-of-scope']} judged out of scope"
                          + (f"; {counts['not_screened']} lower-ranked candidates not read"
                             if counts["not_screened"] else "") + ".")
    return {"plan": plan, "counts": counts, "items": items, "stopped": stopped}


# --------------------------------------------------------------------------
# background jobs, for the web editor
# --------------------------------------------------------------------------

class Job:
    """One run in a background thread, with a snapshot the editor can poll."""

    def __init__(self, params: dict):
        self.id = uuid.uuid4().hex[:12]
        self.params = params
        self.state = "running"          # running | done | cancelled | failed
        self.stage = "plan"
        self.message = "Starting..."
        self.log: list[str] = []
        self.plan: dict | None = None
        self.counts: dict = {}
        self.items: list[dict] = []
        self.error = ""
        self.started = time.time()
        self.finished: float | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def report(self, kind: str, **data) -> None:
        with self._lock:
            if kind == "stage":
                self.stage, self.message = data["stage"], data.get("message", "")
            elif kind == "log":
                self.log.append(data["message"])
            elif kind == "plan":
                self.plan = data["plan"]
            elif kind == "counts":
                self.counts = data["counts"]
            elif kind == "item":
                self.items.append(data["item"])

    def cancel(self) -> None:
        self._stop.set()

    def start(self) -> "Job":
        threading.Thread(target=self._work, name=f"bulk-import-{self.id}", daemon=True).start()
        return self

    def _work(self) -> None:
        try:
            result = run(**self.params, report=self.report, should_stop=self._stop.is_set)
            state, error = ("cancelled" if result["stopped"] else "done"), ""
        except BulkError as exc:
            state, error = "failed", str(exc)
        except Exception as exc:        # a bug or an outage must end the job, not hang the editor
            state, error = "failed", f"{type(exc).__name__}: {_brief(exc)}"
        with self._lock:
            self.state, self.error, self.finished = state, error, time.time()
            self.stage = "done"
            self.message = {"done": "Finished.", "cancelled": "Stopped.", "failed": error}[state]
        if state != "failed" and self.items:
            save_result(self.snapshot())

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "id": self.id, "title": self.params.get("title") or _job_title(self.params),
                "state": self.state, "stage": self.stage, "message": self.message,
                "log": self.log[-200:], "plan": self.plan, "counts": dict(self.counts),
                "items": list(self.items), "error": self.error,
                "elapsed": round((self.finished or time.time()) - self.started, 1),
                "request": {k: self.params.get(k) for k in ("prompt", "themes", "subthemes", "date_from",
                                                            "date_to", "max_papers", "sources", "queries")},
            }


_JOBS: dict[str, Job] = {}
_JOBS_LOCK = threading.Lock()


def start_job(params: dict) -> Job:
    """Start a run unless one is already going (the model and the indexes are shared)."""
    allowed = {"prompt", "themes", "subthemes", "date_from", "date_to", "max_papers", "sources", "queries"}
    params = {k: v for k, v in params.items() if k in allowed and v not in (None, "", [])}
    with _JOBS_LOCK:
        running = next((j for j in _JOBS.values() if j.state == "running"), None)
        if running:
            raise BulkError("A bulk import is already running. Stop it first, or wait for it to finish.")
        job = Job(params)
        _JOBS[job.id] = job
        for old in list(_JOBS)[:-5]:        # keep the last few, so a reloaded page finds its results
            del _JOBS[old]
    return job.start()


def get_job(job_id: str = "") -> Job | None:
    """A job by id, or the most recent one: of this run of the editor, else the latest saved."""
    with _JOBS_LOCK:
        if job_id:
            job = _JOBS.get(job_id)
        else:
            job = next(reversed(_JOBS.values()), None)
    if job is not None:
        return job
    saved = saved_results()
    wanted = job_id or (saved[0]["id"] if saved else "")
    return SavedJob.load(wanted) if wanted else None


# --------------------------------------------------------------------------
# saved results, and candidates prepared elsewhere
# --------------------------------------------------------------------------
# Every finished search is written to .xrai/bulk/<id>.json (git-ignored), so
# its results outlive the editor process and can be reopened. The same format
# carries candidate papers prepared outside the editor -- by a literature
# survey, an agent, a colleague -- which `queue_folder` reads from a folder of
# entry files, so they are verified in the editor like any search result.

SAVED_DIR = REPO_ROOT / ".xrai" / "bulk"
_SAVED_ID = re.compile(r"[a-z0-9-]{1,64}")
# A candidate file's own verdict, from a separate checking pass, mapped onto the editor's groups.
_FOLDER_VERDICTS = {"keep": "match", "match": "match", "borderline": "borderline", "reject": "out-of-scope"}


def _job_title(params: dict) -> str:
    words = " ".join(str(params.get("prompt") or "").split())
    if words:
        return words if len(words) <= 80 else words[:79] + "…"
    subs = params.get("subthemes") or []
    return ("Sub-themes: " + ", ".join(subs))[:80] if subs else "Search"


def save_result(snapshot: dict) -> Path | None:
    """Write a finished result to SAVED_DIR. Never raises: losing the copy only costs a re-run."""
    try:
        SAVED_DIR.mkdir(parents=True, exist_ok=True)
        snapshot = {**snapshot, "saved": now_stamp()}
        path = SAVED_DIR / f"{snapshot['id']}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        return path
    except (OSError, TypeError, ValueError, KeyError):
        return None


def saved_results() -> list[dict]:
    """The saved results, newest first: id, title, when, how many papers."""
    out = []
    for path in SAVED_DIR.glob("*.json") if SAVED_DIR.is_dir() else []:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or data.get("id") != path.stem:
            continue
        out.append({"id": data["id"], "title": str(data.get("title") or "Search"), "saved": str(data.get("saved") or ""),
                    "count": len(data.get("items") or []), "kind": data.get("kind", "search")})
    return sorted(out, key=lambda r: r["saved"], reverse=True)


class SavedJob:
    """A saved result, answering like a finished Job."""

    def __init__(self, data: dict):
        self.data, self.id, self.state = data, data["id"], data.get("state", "done")

    @classmethod
    def load(cls, job_id: str) -> "SavedJob | None":
        if not _SAVED_ID.fullmatch(job_id or ""):
            return None
        try:
            data = json.loads((SAVED_DIR / f"{job_id}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return cls(data) if isinstance(data, dict) and data.get("id") == job_id else None

    def cancel(self) -> None:
        pass

    def snapshot(self) -> dict:
        return dict(self.data)


def _venues_from_index(index: Path | None) -> dict[str, str]:
    """Venues (and citation counts) from a survey index whose lines end in `folder/<id>.yaml`.

    Matches the SURVEY.md written by the literature survey: '... — Authors (year). Venue, N cites, type. ...'.
    """
    venues: dict[str, str] = {}
    if not index or not index.is_file():
        return venues
    line_re = re.compile(r"\(\d{4}\)\.\s+(.+?),\s+(\d+)\s+cites?,.*`[\w-]+/([a-z0-9]+)\.yaml`")
    for line in index.read_text(encoding="utf-8").splitlines():
        m = line_re.search(line)
        if m:
            venues[m.group(3)] = f"{m.group(1).strip()} · {m.group(2)} citations"
    return venues


def _verdicts_from(paths) -> dict[str, dict]:
    """{id: {verdict, reason, changed}} from JSON-lines files of a checking pass."""
    found: dict[str, dict] = {}
    for path in paths:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("id"):
                found[str(row["id"])] = row
    return found


def folder_items(folders, *, verdicts=None, index: Path | None = None, papers: list[dict] | None = None,
                 label: str = "") -> tuple[list[dict], dict]:
    """Candidate entry files from folders, as bulk-import results. Reads only; writes nothing.

    `folders` is a list of (path, verdict): every *.yaml in a folder is one
    candidate, in the given group unless `verdicts` (from a checking pass)
    names another. The classification in each file becomes the suggestion
    (it was proposed outside the editor, so a person still checks it); the
    facts become the entry. Candidates the database already holds are left out.
    """
    import yaml
    from validate_yaml import validate_structure
    papers = load_papers(fill_defaults=False) if papers is None else papers
    verdicts = verdicts or {}
    venues = _venues_from_index(index)
    counts = {"found": 0, "known": 0, "invalid": 0, "match": 0, "borderline": 0, "other-theme": 0,
              "out-of-scope": 0, "off-request": 0, "unscreened": 0}
    items, keys = [], set()
    for folder, default in folders:
        folder = Path(folder)
        if not folder.is_dir():
            raise BulkError(f"{folder} is not a folder")
        for path in sorted(folder.glob("*.yaml")):
            counts["found"] += 1
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError):
                counts["invalid"] += 1
                continue
            if not isinstance(data, dict) or not data.get("title") or not data.get("authors"):
                counts["invalid"] += 1
                continue
            facts = {k: data[k] for k in FACT_FIELDS if data.get(k)}
            facts.update({k: str(data[k]) for k in ("year",) if data.get(k)})
            for k in ("code", "project_page"):
                if data.get(k):
                    facts[k] = data[k]
            if query.find_duplicates(title=facts.get("title", ""), doi=str(facts.get("doi") or ""),
                                     arxiv_id=str(facts.get("arxiv_id") or ""), url=str(facts.get("paper") or ""),
                                     papers=papers):
                counts["known"] += 1
                continue
            key = next(iter(candidate_keys(facts)), f"file:{path.stem}")
            if key in keys:
                continue
            keys.add(key)
            checked = verdicts.get(str(data.get("id") or path.stem), {})
            verdict = _FOLDER_VERDICTS.get(str(checked.get("verdict") or ""), default)
            suggestion = {
                "in_scope": verdict != "out-of-scope", "scope_reason": str(checked.get("reason") or ""),
                "primary_category": data.get("primary_category") or "", "subthemes": list(data.get("subthemes") or []),
                "type": data.get("type") or "", "tags": list(data.get("tags") or []),
                "xr": list(data.get("xr") or []), "lifecycle": list(data.get("lifecycle") or []),
                "evidence": [], "dropped_quotes": 0,
            }
            warnings = []
            if not facts.get("abstract"):
                warnings.append("No abstract in this file: paste it from the paper before saving.")
            if facts.get("arxiv_id") and not facts.get("doi"):
                warnings.append("Preprint: SCOPE.md asks preprints to show clear impact (accepted at a venue, widely "
                                "cited, or with released code or data). Check that before keeping it.")
            if str(facts.get("year", "")) > str(date.today().year):
                warnings.append(f"Year {facts['year']}: probably an article in press dated to a future issue. "
                                "Check the year on the publisher's page.")
            problems = [e.split(": ", 1)[-1] for e in validate_structure([{**data, "bibtex": "@misc{x, title={x}}",
                                                                           "id": data.get("id") or "x"}])
                        if "bibtex" not in e and "citation key" not in e and "'abstract'" not in e]
            warnings += [f"Check: {e}" for e in problems[:4]]
            if checked.get("changed"):
                warnings.append(f"The checking pass changed: {checked['changed']}")
            entry = {"id": str(data.get("id") or ""), **facts}
            entry.setdefault("added_date", now_stamp())
            counts[verdict] = counts.get(verdict, 0) + 1
            items.append({
                "key": key, "entry": entry,
                "provenance": {k: "survey" for k in facts if k in FACT_FIELDS and k != "date_source"},
                "duplicates": [], "warnings": warnings, "suggestion": suggestion, "verdict": verdict,
                "reason": suggestion["scope_reason"], "venue": venues.get(path.stem, ""), "note": "",
                "preprint": bool(facts.get("arxiv_id") and not facts.get("doi")),
                "found_by": [{"source": label or folder.parent.name, "query": folder.name}], "score": 0.0,
            })
    order = {"match": 0, "borderline": 1, "out-of-scope": 2}
    items.sort(key=lambda i: (order.get(i["verdict"], 3), i["suggestion"]["primary_category"],
                              (i["suggestion"]["subthemes"] or [""])[0], i["entry"]["title"].lower()))
    return items, counts


def queue_folder(folders, *, title: str, verdicts=None, index: Path | None = None, label: str = "") -> dict:
    """Read candidate folders and save them as a result the editor's Bulk smart import opens."""
    items, counts = folder_items(folders, verdicts=verdicts, index=index, label=label)
    now = time.time()
    snapshot = {
        "id": "folder-" + uuid.uuid4().hex[:10], "title": title, "kind": "folder", "state": "done", "stage": "done",
        "message": "Loaded.", "plan": None, "counts": counts, "items": items, "error": "", "elapsed": 0,
        "log": [f"{counts['found']} files read from {', '.join(str(f) for f, _ in folders)}",
                f"{counts['known']} already in the database and {counts['invalid']} unreadable, left out",
                f"{len(items)} candidates: {counts['match']} kept, {counts['borderline']} borderline"
                + (f", {counts['out-of-scope']} rejected" if counts["out-of-scope"] else "")],
        "request": {}, "started": now,
    }
    path = save_result(snapshot)
    if path is None:
        raise BulkError(f"could not write {SAVED_DIR}")
    return {"id": snapshot["id"], "path": str(path), "counts": counts, "items": len(items)}


# --------------------------------------------------------------------------
# command line
# --------------------------------------------------------------------------

def main(argv=None, prog: str | None = None) -> int:
    import argparse
    import json
    ap = argparse.ArgumentParser(prog=prog, description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("prompt", nargs="*", help="what to look for, in your own words")
    ap.add_argument("--theme", action="append", default=[], choices=PRIMARY_CATEGORIES, metavar="THEME")
    ap.add_argument("--subtheme", action="append", default=[], choices=SUBTHEME_NAMES, metavar="SUBTHEME")
    ap.add_argument("--from", dest="date_from", default="", help="first publication day, YYYY-MM-DD")
    ap.add_argument("--to", dest="date_to", default="", help="last publication day, YYYY-MM-DD")
    ap.add_argument("--max", type=int, default=DEFAULT_MAX_PAPERS, help="stop after this many papers fit")
    ap.add_argument("--sources", default=",".join(DEFAULT_SOURCES))
    ap.add_argument("--query", action="append", default=[], help="a search query of your own (repeatable)")
    ap.add_argument("--no-model", action="store_true", help="built-in queries and keyword screening only")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    def report(kind, **data):
        if kind in ("stage", "log"):
            print(f"  {data['message']}", file=sys.stderr)

    try:
        result = run(" ".join(a.prompt), themes=a.theme, subthemes=a.subtheme, date_from=a.date_from,
                     date_to=a.date_to, max_papers=a.max, sources=[s.strip() for s in a.sources.split(",")],
                     queries=a.query, use_model=False if a.no_model else None, report=report)
    except BulkError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    order = {"match": 0, "unscreened": 1, "other-theme": 2, "out-of-scope": 3}
    for item in sorted(result["items"], key=lambda i: order.get(i["verdict"], 4)):
        e, s = item["entry"], item["suggestion"] or {}
        link = f"https://arxiv.org/abs/{e['arxiv_id']}" if e.get("arxiv_id") else e.get("paper", "")
        print(f"[{item['verdict']}] {e['title']}\n    {e.get('year')} | {item['venue']} | {link}")
        if s.get("primary_category"):
            print(f"    {s['primary_category']} | {'; '.join(s['subthemes'])}")
        if item["reason"]:
            print(f"    {item['reason']}")
    print("\nNothing was written. To add one: python xrai.py add <arXiv id or DOI>, "
          "or use Bulk smart import in the editor (python editor.py).")
    return 0


def queue_main(argv=None, prog: str | None = None) -> int:
    """Command line for queue_folder: candidates prepared elsewhere, into the editor."""
    import argparse
    ap = argparse.ArgumentParser(prog=prog, description=(
        "Put a folder of candidate entry files into the editor's Bulk smart import, to verify one by one. "
        "Reads only: nothing is written to data/papers/."))
    ap.add_argument("folders", nargs="+", metavar="FOLDER[=GROUP]",
                    help="a folder of <id>.yaml files; GROUP is match (default) or borderline, "
                         "and a folder named 'borderline' is borderline")
    ap.add_argument("--title", default="", help="how the result is named in the editor")
    ap.add_argument("--verdicts", nargs="*", default=[], help="JSON-lines files of a checking pass: {id, verdict, reason}")
    ap.add_argument("--index", default="", help="a SURVEY.md-style index to take venues and citation counts from")
    a = ap.parse_args(argv)
    folders = []
    for spec in a.folders:
        path, _, group = spec.partition("=")
        group = group or ("borderline" if Path(path).name == "borderline" else "match")
        if group not in ("match", "borderline"):
            print(f"error: the group of {path} must be match or borderline", file=sys.stderr)
            return 1
        folders.append((Path(path).expanduser(), group))
    import glob
    files = [Path(f) for pattern in a.verdicts
             for f in (sorted(glob.glob(str(Path(pattern).expanduser()))) if any(c in pattern for c in "*?[") else [pattern])]
    title = a.title or f"Candidates from {folders[0][0].parent.name or folders[0][0].name}"
    try:
        result = queue_folder(folders, title=title, verdicts=_verdicts_from(files),
                              index=Path(a.index).expanduser() if a.index else None)
    except BulkError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    c = result["counts"]
    print(f"{result['items']} candidates saved for the editor ({c['match']} kept, {c['borderline']} borderline); "
          f"{c['known']} already in the database and {c['invalid']} unreadable files were left out.")
    print("Open them: python editor.py, then Bulk smart import (the list is the latest result).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
