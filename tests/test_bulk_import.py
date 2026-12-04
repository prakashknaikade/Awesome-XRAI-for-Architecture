"""Bulk smart import, without network or a model: the indexes and the classifier are stubbed."""
import json
import threading
import time
from datetime import date

import pytest

import bulk_import as bulk
import classify
import llm
from conftest import make_paper
from taxonomy import SUBTHEME_NAMES

TODAY = date(2026, 12, 1)
FLOORPLAN = "Floorplan Reconstruction and Parameterization"
RECONSTRUCTION = "Geometric 3D Reconstruction"
CAPTURE = "Reality Capture and Digital Twins"


def candidate(source="arxiv", **fields) -> dict:
    """A search result as an index function returns it."""
    c = {"title": "Scan-to-BIM from indoor point clouds with deep learning", "authors": "Ada Byron, Carl Gauss",
         "year": "2026", "publication_date": "2026-09-01", "date_source": "manual",
         "abstract": "We reconstruct building information models of indoor rooms from point clouds with a neural network.",
         "paper": "https://doi.org/10.1000/a1", "doi": "10.1000/a1", "venue": "Automation in Construction",
         "note": "", "preprint": False}
    c.update(fields)
    c = {k: v for k, v in c.items() if v != ""} | {"note": c["note"], "venue": c["venue"]}
    origin = "index" if source == "openalex" else "registry"
    c["provenance"] = {k: origin for k in bulk.FACT_FIELDS if c.get(k) and k != "date_source"}
    return c


def suggestion(**over) -> dict:
    s = {"in_scope": True, "scope_reason": "buildings and AI", "primary_category": CAPTURE,
         "subthemes": [FLOORPLAN], "type": "research", "tags": ["Floor Plan Reconstruction and Parametrization", "scan-to-BIM"],
         "xr": ["none"], "lifecycle": ["operation"], "evidence": [], "dropped_quotes": 0}
    s.update(over)
    return s


@pytest.fixture
def indexes(monkeypatch):
    """Replace the three indexes; returns the dict a test fills with rows per index."""
    rows = {"arxiv": [], "crossref": [], "openalex": []}
    asked = []

    def make(name):
        def search(q, first, last, limit=25):
            asked.append((name, q, first, last))
            return [dict(r, provenance=dict(r["provenance"])) for r in rows[name]]
        return search

    monkeypatch.setattr(bulk, "SOURCES", {name: make(name) for name in rows})
    monkeypatch.setattr(bulk, "registry_abstract_for", lambda doi: "")
    monkeypatch.setattr(bulk, "_PACE", {})                # no courtesy pauses in tests
    rows["asked"] = asked
    return rows


@pytest.fixture
def model(monkeypatch):
    """A classifier that answers from a table keyed by title; everything else fits."""
    answers = {}
    calls = []

    def fake_suggest(entry, papers=None, model=None):
        calls.append(entry["title"])
        answer = answers.get(entry["title"], suggestion())
        if isinstance(answer, Exception):
            raise answer
        return answer

    def fake_fit(request, entry):
        asked.append((request, entry["title"]))
        answer = answers.get("fit:" + entry["title"], (True, "about the request"))
        if isinstance(answer, Exception):
            raise answer
        return answer

    asked = []
    monkeypatch.setattr(classify, "suggest", fake_suggest)
    monkeypatch.setattr(bulk, "fits_request", fake_fit)
    answers["calls"] = calls
    answers["asked"] = asked
    return answers


# ---- the publication window ----------------------------------------------

@pytest.mark.parametrize("text, first, last", [
    ("scan-to-BIM papers from the last 6 months", "2026-06-01", "2026-12-01"),
    ("past year of heritage work", "2025-12-01", "2026-12-01"),
    ("past two weeks", "2026-11-17", "2026-12-01"),
    ("last 30 days", "2026-11-01", "2026-12-01"),
    ("since March 2026", "2026-03-01", "2026-12-01"),
    ("since 2026-03-15", "2026-03-15", "2026-12-01"),
    ("after Jan 2026", "2026-01-01", "2026-12-01"),
    ("from 2024 to 2025", "2024-01-01", "2025-12-31"),
    ("floor plans 2024-2026", "2024-01-01", "2026-12-01"),       # never past today
    ("digital twins in 2025", "2025-01-01", "2025-12-31"),
    ("this year", "2026-01-01", "2026-12-01"),
    ("everything since the survey", "2025-12-25", "2026-12-01"),
    ("from 2026-01-01 to 2026-06-30", "2026-01-01", "2026-06-30"),
    ("between March 2026 and June 2026", "2026-03-01", "2026-06-30"),
    ("published before 2024", "2014-01-01", "2023-12-31"),
    ("until 2024", "2015-01-01", "2024-12-31"),
    ("papers published after 2025", "2026-01-01", "2026-12-01"),       # after a year: the next one
    ("since 2025", "2025-01-01", "2026-12-01"),
    ("in the last decade", "2016-12-01", "2026-12-01"),
    ("last few months", "2026-09-01", "2026-12-01"),
])
def test_a_window_is_read_off_the_request(text, first, last):
    got = bulk.parse_window(text, TODAY)
    assert got and (got[0].isoformat(), got[1].isoformat()) == (first, last)
    assert got[2] in text


@pytest.mark.parametrize("text", [
    "gaussian splatting for heritage", "BIM in 2031", "since 2026-13-40", "",
    # a year that is the subject of the request, not when to look
    "buildings built from 1950 to 1970 retrofits", "retrofit of 1970 housing stock with machine learning",
    "1990-2000 heritage buildings", "a dataset of 2000 floor plans", "ISO 19650-2018 compliance checking",
])
def test_a_request_without_a_usable_window_has_none(text):
    assert bulk.parse_window(text, TODAY) is None


def test_given_dates_win_then_the_request_then_the_last_year():
    assert bulk.resolve_window("last 6 months", "2026-01-01", "2026-02-01", TODAY) == {
        "from": "2026-01-01", "to": "2026-02-01", "source": "form", "phrase": ""}
    assert bulk.resolve_window("last 6 months", today=TODAY)["source"] == "prompt"
    assert bulk.resolve_window("floor plans", today=TODAY) == {
        "from": "2025-12-01", "to": "2026-12-01", "source": "default", "phrase": ""}
    # one date is enough; the end is never after today
    assert bulk.resolve_window("", "2026-10-01", "2030-01-01", TODAY)["to"] == "2026-12-01"
    assert bulk.resolve_window("", "", "2026-06-30", TODAY)["from"] == "2025-06-30"


@pytest.mark.parametrize("first, last", [("2026-12-31", "2026-01-01"), ("yesterday", "")])
def test_a_window_that_cannot_be_searched_is_refused(first, last):
    with pytest.raises(bulk.BulkError):
        bulk.resolve_window("", first, last, TODAY)


# ---- the plan --------------------------------------------------------------

def test_every_subtheme_has_search_phrases_of_its_own():
    # A taxonomy change must come with phrases for the new or renamed sub-theme.
    assert set(bulk.SEED_QUERIES) == set(SUBTHEME_NAMES)
    for name, phrases in bulk.SEED_QUERIES.items():
        assert len(bulk.clean_queries(phrases)) >= 2, name


def test_queries_are_reduced_to_plain_distinct_keywords():
    got = bulk.clean_queries(['"scan-to-BIM" AND (point cloud) 2026', "point cloud scan-to-BIM", "BIM",
                              "one two three four five six seven", "  "])
    assert got == ["scan-to-BIM point cloud", "one two three four five six"]


def test_without_a_model_the_request_and_the_subthemes_supply_the_queries():
    got, origin = bulk.plan_queries("LLM agents for BIM authoring", [FLOORPLAN, RECONSTRUCTION], use_model=False)
    assert origin == "built-in" and got[0] == "LLM agents BIM authoring"
    assert "scan-to-BIM point cloud" in got and "indoor scene reconstruction" in got
    assert len(got) <= bulk.MAX_QUERIES


def test_the_model_writes_the_queries_and_is_told_the_subthemes(monkeypatch):
    seen = {}

    def fake(system, user, schema, **kwargs):
        seen["system"], seen["user"] = system, user
        return {"queries": ["BIM authoring language model", "language model BIM authoring", "IFC generation agent", "x"]}

    monkeypatch.setattr(llm, "complete_json", fake)
    got, origin = bulk.plan_queries("LLM agents for BIM authoring", [FLOORPLAN])
    # the model's distinct queries, then the request itself, which is short enough to be one
    assert (got, origin) == (["BIM authoring language model", "IFC generation agent", "LLM agents BIM authoring"], "model")
    # With a request, the sub-theme is named for context only: its tags and example phrases would
    # come back as queries about things nobody asked for.
    assert "3.2 Floorplan Reconstruction and Parameterization (context only)" not in seen["user"]
    assert "3.2 Floorplan Reconstruction and Parameterization" in seen["user"] and "context only" in seen["user"]
    assert "scan-to-BIM" not in seen["user"] and "real estate" not in seen["system"]


def test_subthemes_chosen_without_a_request_are_each_searched_whatever_the_model_writes(monkeypatch):
    seen = {}

    def fake(system, user, schema, **kwargs):
        seen["user"], seen["schema"] = user, schema
        return {"queries": ["occupancy sensing office building", "indoor scene reconstruction lidar"]}

    monkeypatch.setattr(llm, "complete_json", fake)
    got, origin = bulk.plan_queries("", list(SUBTHEME_NAMES))
    assert origin == "model" and len(got) == 15 == seen["schema"]["properties"]["queries"]["maxItems"]
    assert all(bulk.SEED_QUERIES[name][0] in got for name in SUBTHEME_NAMES)
    assert "for example: scan-to-BIM point cloud" in seen["user"]


def test_without_a_model_every_chosen_subtheme_still_gets_a_query():
    got, origin = bulk.plan_queries("", list(SUBTHEME_NAMES), use_model=False)
    assert origin == "built-in" and len(got) == 15
    assert all(bulk.SEED_QUERIES[name][0] in got for name in SUBTHEME_NAMES)
    assert bulk.query_budget([FLOORPLAN]) == bulk.MAX_QUERIES


def test_queries_that_only_reshuffle_the_same_words_count_once():
    got = bulk.clean_queries(["AR VR construction safety training BIM", "construction safety training AR VR",
                              "VR safety training construction site", "immersive hazard recognition workers",
                              "floor plan generation", "floor plan reconstruction"], max_words=4, overlap=0.6)
    assert got == ["AR VR construction safety", "immersive hazard recognition workers", "floor plan generation",
                   "floor plan reconstruction"]


@pytest.mark.parametrize("request_text, query", [("3D reconstruction", "3D reconstruction"), ("HBIM", "HBIM"),
                                                 ("4D BIM", "4D BIM"), ("QA/QC of BIM models", "QA QC BIM models")])
def test_short_technical_requests_become_queries_without_a_model(request_text, query):
    assert bulk.plan_queries(request_text, [], use_model=False) == ([query], "built-in")


@pytest.mark.parametrize("answer", [llm.LLMError("down"), {"queries": ["x"]}, {"nonsense": 1}, ["not", "a", "dict"]])
def test_a_model_that_fails_or_rambles_falls_back_to_the_built_in_queries(monkeypatch, answer):
    def fake(*args, **kwargs):
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(llm, "complete_json", fake)
    got, origin = bulk.plan_queries("", [FLOORPLAN])
    assert origin == "built-in" and got == bulk.clean_queries(bulk.SEED_QUERIES[FLOORPLAN])


# ---- merging and ranking ---------------------------------------------------

def test_the_same_paper_from_three_indexes_is_one_candidate_with_the_best_record():
    title = "Scan-to-BIM from indoor point clouds"
    rows = [
        dict(candidate("openalex", title=title, abstract="From the index."), found_by=[{"source": "openalex", "query": "q"}]),
        dict(candidate("crossref", title=title + ".", abstract=""), found_by=[{"source": "crossref", "query": "q"}]),
        dict(candidate("arxiv", title="Another paper entirely", doi="", arxiv_id="2609.00001",
                       paper="https://arxiv.org/pdf/2609.00001.pdf"), found_by=[{"source": "arxiv", "query": "q"}]),
    ]
    merged = bulk.merge_candidates(rows)
    assert [c["key"] for c in merged] == ["arxiv:2609.00001", "doi:10.1000/a1"]
    same = merged[1]
    assert same["provenance"]["title"] == "registry"            # Crossref's record, not the index's
    assert same["abstract"] == "From the index." and same["provenance"]["abstract"] == "index"
    assert [f["source"] for f in same["found_by"]] == ["crossref", "openalex"]


def test_records_without_authors_or_a_year_are_not_candidates():
    rows = [dict(candidate(authors=""), found_by=[{"source": "crossref", "query": "q"}]),
            dict(candidate(year="in press", doi="10.1000/b"), found_by=[{"source": "crossref", "query": "q"}])]
    assert bulk.merge_candidates(rows) == []


def test_the_requests_words_in_a_title_outrank_the_same_words_in_an_abstract():
    words = bulk.keywords("scan-to-BIM point clouds")
    in_title = candidate(title="Scan-to-BIM from point clouds", abstract="Buildings and deep learning.")
    in_abstract = candidate(title="A neural method for buildings", abstract="We study scan-to-BIM with point clouds.")
    unrelated = candidate(title="Protein folding", abstract="Chemistry.")
    scores = [bulk.relevance(dict(c, found_by=[{}]), words) for c in (in_title, in_abstract, unrelated)]
    assert scores[0] > scores[1] > scores[2] == 0


# ---- the verdict -----------------------------------------------------------

def test_the_verdict_follows_scope_first_and_then_what_was_asked_for():
    assert bulk.judge(suggestion(in_scope=False, scope_reason="robotics"), [], [FLOORPLAN]) == ("out-of-scope", "robotics")
    assert bulk.judge(suggestion(), [], [FLOORPLAN])[0] == "match"
    assert bulk.judge(suggestion(), [], [])[0] == "match"                       # nothing asked for: any sub-theme fits
    assert bulk.judge(suggestion(subthemes=[RECONSTRUCTION]), [], [FLOORPLAN])[0] == "other-theme"
    assert bulk.judge(suggestion(subthemes=[RECONSTRUCTION]), [CAPTURE], [])[0] == "match"     # a whole theme asked for
    assert bulk.judge(suggestion(primary_category="", subthemes=[]), [], [])[0] == "unscreened"


# ---- the whole run ---------------------------------------------------------

def test_a_run_drops_known_papers_merges_and_sorts_the_rest_by_verdict(indexes, model):
    known = make_paper()
    indexes["arxiv"] = [
        candidate(title=known["title"], doi="", arxiv_id="2308.04079", paper=known["paper"], preprint=True),
        candidate(title="Scan-to-BIM point clouds with graph networks for buildings", doi="", arxiv_id="2610.00002",
                  paper="https://arxiv.org/pdf/2610.00002.pdf", preprint=True, note="Accepted at CVPR 2027"),
    ]
    indexes["crossref"] = [
        candidate(),
        candidate(title="Heritage building scan-to-BIM point clouds by photogrammetry and learning", doi="10.1000/h"),
        candidate(title="Scan-to-BIM point clouds for robot arms in buildings using machine learning", doi="10.1000/r"),
        candidate(title="Scan-to-BIM of building point clouds with neural reconstruction", doi="10.1000/n", abstract=""),
    ]
    indexes["openalex"] = [candidate("openalex", abstract="An index abstract.")]       # the same DOI as Crossref's first
    model["Heritage building scan-to-BIM point clouds by photogrammetry and learning"] = suggestion(
        primary_category="Heritage Conservation and Cultural Preservation", subthemes=["Digital Documentation and Archiving"])
    model["Scan-to-BIM point clouds for robot arms in buildings using machine learning"] = suggestion(
        in_scope=False, scope_reason="generic construction robotics")

    log = []
    result = bulk.run("scan-to-BIM from point clouds", subthemes=[FLOORPLAN], queries=["scan-to-BIM point clouds"],
                      date_from="2026-06-01", date_to="2026-12-01", use_model=True, papers=[known], today=TODAY,
                      report=lambda kind, **data: log.append((kind, data)))

    assert result["plan"]["queries"] == ["scan-to-BIM point clouds"] and result["plan"]["queries_by"] == "yours"
    assert {(name, first.isoformat(), last.isoformat()) for name, _, first, last in indexes["asked"]} == {
        (name, "2026-06-01", "2026-12-01") for name in ("arxiv", "crossref", "openalex")}
    counts = result["counts"]
    assert counts["found"] == 7 and counts["known"] == 1 and counts["candidates"] == 5
    by_verdict = {}
    for item in result["items"]:
        by_verdict.setdefault(item["verdict"], []).append(item)
    assert {v: len(items) for v, items in by_verdict.items()} == {
        "match": 2, "other-theme": 1, "out-of-scope": 1, "unscreened": 1}
    assert by_verdict["out-of-scope"][0]["reason"] == "generic construction robotics"
    assert "no abstract" in by_verdict["unscreened"][0]["reason"]
    assert len(model["calls"]) == 4                                 # no model call without an abstract

    ids = [item["entry"]["id"] for item in result["items"]]
    assert len(set(ids)) == len(ids) and all(ids) and known["id"] not in ids
    preprint = next(i for i in result["items"] if i["entry"].get("arxiv_id") == "2610.00002")
    assert preprint["preprint"] and any("Accepted at CVPR 2027" in w for w in preprint["warnings"])
    assert all(set(i) >= {"entry", "provenance", "suggestion", "warnings", "duplicates"} for i in result["items"])
    assert not any("bibtex" in i["entry"] or "primary_category" in i["entry"] for i in result["items"])  # facts only
    assert [kind for kind, _ in log if kind == "stage"] and sum(kind == "item" for kind, _ in log) == 5
    json.dumps(result)                                              # what the editor receives


def test_a_run_stops_once_enough_fit_and_says_what_it_left_unread(indexes, model):
    indexes["crossref"] = [candidate(title=f"Scan-to-BIM point clouds of buildings with learning, part {i}",
                                     doi=f"10.1000/p{i}") for i in range(10)]
    result = bulk.run(queries=["scan-to-BIM point clouds"], max_papers=3, sources=["crossref"], use_model=True,
                      papers=[], today=TODAY)
    assert result["counts"]["match"] == 3 and len(model["calls"]) == 3
    assert result["counts"]["not_screened"] == 7 and not result["stopped"]


def test_the_model_is_asked_about_at_most_three_candidates_per_paper_wanted(indexes, model):
    indexes["crossref"] = [candidate(title=f"Scan-to-BIM point clouds of buildings with learning, part {i}",
                                     doi=f"10.1000/p{i}") for i in range(10)]
    for i in range(10):
        model[f"Scan-to-BIM point clouds of buildings with learning, part {i}"] = suggestion(in_scope=False)
    result = bulk.run(queries=["scan-to-BIM point clouds"], max_papers=2, sources=["crossref"], use_model=True,
                      papers=[], today=TODAY)
    assert len(model["calls"]) == 2 * bulk.SCREEN_FACTOR and result["counts"]["out-of-scope"] == 6


def test_without_a_model_candidates_are_screened_by_their_words_and_left_unclassified(indexes, model):
    indexes["crossref"] = [candidate(), candidate(title="A study of protein folding", abstract="Chemistry only.",
                                                  doi="10.1000/x")]
    result = bulk.run("scan-to-BIM", subthemes=[FLOORPLAN], sources=["crossref"], use_model=False, papers=[], today=TODAY)
    assert result["plan"]["queries_by"] == "built-in" and result["plan"]["model"] is None
    assert [(i["verdict"], i["suggestion"]) for i in result["items"]] == [("unscreened", None)]
    assert result["items"][0]["entry"]["doi"] == "10.1000/a1" and model["calls"] == []


def test_a_model_that_stops_answering_does_not_stall_the_run(indexes, model):
    indexes["crossref"] = [candidate(title=f"Scan-to-BIM point clouds of buildings with learning, part {i}",
                                     doi=f"10.1000/p{i}") for i in range(6)]
    for i in range(6):
        model[f"Scan-to-BIM point clouds of buildings with learning, part {i}"] = llm.LLMError("timed out")
    log = []
    result = bulk.run(queries=["scan-to-BIM point clouds"], max_papers=4, sources=["crossref"], use_model=True,
                      papers=[], today=TODAY, report=lambda kind, **data: log.append(data.get("message", "")))
    assert len(model["calls"]) == 2                                  # two failures in a row, then keywords only
    assert any("stopped answering" in line for line in log)
    assert result["counts"]["unscreened"] == 4 and result["counts"]["match"] == 0


def test_an_index_that_fails_is_reported_and_the_others_still_count(indexes, model, monkeypatch):
    indexes["arxiv"] = [candidate(doi="", arxiv_id="2610.00002", paper="https://arxiv.org/pdf/2610.00002.pdf")]

    def broken(q, first, last, limit=25):
        raise bulk.BulkError("the index is rate-limiting requests (HTTP 429)")

    monkeypatch.setitem(bulk.SOURCES, "crossref", broken)
    log = []
    result = bulk.run(queries=["scan-to-BIM point clouds", "floor plan reconstruction", "indoor mapping lidar"],
                      use_model=True, papers=[], today=TODAY,
                      report=lambda kind, **data: log.append(data.get("message", "")))
    assert result["counts"]["match"] == 1
    assert sum("Crossref" in line and "failed" in line for line in log) == 2     # gives up after two in a row
    assert any("Crossref: not answering" in line for line in log)


def test_facts_known_only_to_the_index_are_replaced_by_the_registrys(indexes, model, monkeypatch):
    indexes["openalex"] = [candidate("openalex", title="scan-to-bim from indoor point clouds", authors="A. Byron")]
    monkeypatch.setattr(bulk, "from_crossref", lambda doi: {
        "title": "Scan-to-BIM from Indoor Point Clouds", "authors": "Ada Byron, Carl Gauss", "year": "2027",
        "abstract": "", "paper": "https://doi.org/10.1000/a1", "doi": "10.1000/a1"})
    item = bulk.run(queries=["scan-to-BIM point clouds"], sources=["openalex"], use_model=True, papers=[],
                    today=TODAY)["items"][0]
    assert item["entry"]["title"] == "Scan-to-BIM from Indoor Point Clouds" and item["entry"]["year"] == "2027"
    assert item["entry"]["id"] == "byron2027scantobim"
    assert item["provenance"]["title"] == item["provenance"]["authors"] == "registry"
    assert item["provenance"]["abstract"] == "index"                # the registry had none: kept, and flagged
    assert "publication_date" not in item["entry"]                  # the index's day next to the registry's year
    assert any("OpenAlex index" in w for w in item["warnings"])


def test_a_record_no_registry_confirms_is_kept_with_a_warning(indexes, model, monkeypatch):
    indexes["openalex"] = [candidate("openalex")]

    def missing(doi):
        raise bulk.MetadataError("Crossref has no record of DOI 10.1000/a1")

    monkeypatch.setattr(bulk, "from_crossref", missing)
    item = bulk.run(queries=["scan-to-BIM point clouds"], sources=["openalex"], use_model=True, papers=[],
                    today=TODAY)["items"][0]
    assert item["provenance"]["title"] == "index"
    warning = next(w for w in item["warnings"] if "No registry confirmed" in w)
    assert "title" in warning and "authors" in warning and "OpenAlex" in warning


def test_a_missing_abstract_is_looked_up_once_before_giving_up(indexes, model, monkeypatch):
    indexes["crossref"] = [candidate(abstract="")]
    monkeypatch.setattr(bulk, "registry_abstract_for", lambda doi: "Point clouds of buildings become BIM with learning.")
    item = bulk.run(queries=["scan-to-BIM point clouds"], sources=["crossref", "openalex"], use_model=True, papers=[],
                    today=TODAY)["items"][0]
    assert item["verdict"] == "match" and item["provenance"]["abstract"] == "index"


@pytest.mark.parametrize("kwargs", [{}, {"prompt": "   "}, {"prompt": "x", "sources": ["google"]},
                                    {"prompt": "x", "max_papers": "many"}])
def test_a_request_that_cannot_be_run_says_why(kwargs, indexes):
    with pytest.raises(bulk.BulkError):
        bulk.run(**{"use_model": False, "papers": [], **kwargs})


def test_a_run_never_writes_to_the_database(indexes, model, tmp_path, monkeypatch):
    import database
    monkeypatch.setattr(database, "DATA_DIR", tmp_path)
    indexes["crossref"] = [candidate()]
    bulk.run(queries=["scan-to-BIM point clouds"], sources=["crossref"], use_model=True, papers=[], today=TODAY)
    assert list(tmp_path.iterdir()) == []


# ---- reading what the indexes send ------------------------------------------

def test_an_openalex_abstract_is_put_back_in_reading_order():
    assert bulk._openalex_abstract({"point": [1, 4], "Indoor": [0], "clouds": [2], "become": [3]}) == \
        "Indoor point clouds become point"
    assert bulk._openalex_abstract(None) == ""


def test_openalex_results_become_candidates_and_arxiv_dois_become_arxiv_ids(monkeypatch):
    monkeypatch.setattr(bulk, "_get_json", lambda url, params, timeout=30: {"results": [
        {"doi": "https://doi.org/10.1016/J.AUTCON.2026.1", "display_name": "A <i>BIM</i> paper", "publication_date": "2026-07-31",
         "publication_year": 2026, "authorships": [{"author": {"display_name": "Ada Byron"}}],
         "abstract_inverted_index": {"Text": [0]}, "primary_location": {"source": {"display_name": "Automation in Construction"}}},
        {"doi": "https://doi.org/10.48550/arXiv.2610.00002", "display_name": "A preprint", "publication_year": 2026,
         "authorships": [{"author": {"display_name": "Carl Gauss"}}], "primary_location": {}},
        {"doi": None, "display_name": "Nothing to check it against", "publication_year": 2026, "authorships": []},
    ]})
    first, second = bulk.search_openalex("q", date(2026, 6, 1), TODAY)
    assert first["title"] == "A BIM paper" and first["doi"] == "10.1016/j.autcon.2026.1"
    assert first["venue"] == "Automation in Construction" and set(first["provenance"].values()) == {"index"}
    assert second["arxiv_id"] == "2610.00002" and "doi" not in second and second["preprint"]
    assert second["paper"] == "https://arxiv.org/pdf/2610.00002.pdf"


def test_crossref_results_become_candidates_with_registry_provenance(monkeypatch):
    seen = {}

    def fake(url, params, timeout=30):
        seen.update(params)
        return {"message": {"items": [{
            "DOI": "10.3390/APP16168248", "title": ["AI-Assisted <i>Scan-to-BIM</i>"],
            "author": [{"given": "Vincenzo", "family": "Alfio"}], "published": {"date-parts": [[2026, 8, 19]]},
            "abstract": "<jats:p>This paper shows a workflow.</jats:p>", "container-title": ["Applied Sciences"],
            "URL": "https://doi.org/10.3390/app16168248"}]}}

    monkeypatch.setattr(bulk, "_get_json", fake)
    (got,) = bulk.search_crossref("scan-to-BIM", date(2026, 6, 1), TODAY)
    assert "from-pub-date:2026-06-01,until-pub-date:2026-12-01" in seen["filter"]
    assert got["title"] == "AI-Assisted Scan-to-BIM" and got["doi"] == "10.3390/app16168248"
    assert got["abstract"] == "This paper shows a workflow." and got["publication_date"] == "2026-08-19"
    assert got["venue"] == "Applied Sciences" and set(got["provenance"].values()) == {"registry"}


def test_requests_to_one_host_are_spaced_out(monkeypatch):
    slept = []
    clock = [100.0]
    monkeypatch.setattr(bulk.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(bulk.time, "sleep", lambda s: (slept.append(round(s, 2)), clock.__setitem__(0, clock[0] + s)))
    monkeypatch.setattr(bulk, "_LAST_CALL", {})
    for _ in range(3):
        bulk._wait_turn("api.crossref.org")
    assert slept == [1.1, 1.1]                                       # the first goes at once


# ---- background jobs ---------------------------------------------------------

def wait_for(job, timeout=10.0):
    deadline = time.time() + timeout
    while job.state == "running" and time.time() < deadline:
        time.sleep(0.01)
    return job.snapshot()


@pytest.fixture
def no_jobs(monkeypatch):
    monkeypatch.setattr(bulk, "_JOBS", {})


def test_a_job_runs_in_the_background_and_its_snapshot_is_what_the_editor_polls(indexes, model, no_jobs, monkeypatch):
    monkeypatch.setattr(llm, "status", lambda: {"available": False, "model": "none", "hint": "no model here"})
    monkeypatch.setattr(bulk, "load_papers", lambda fill_defaults=False: [])
    indexes["crossref"] = [candidate()]
    job = bulk.start_job({"prompt": "scan-to-BIM point clouds", "sources": ["crossref"], "max_papers": 3,
                          "queries": [], "date_from": "", "ignored": "x"})
    snap = wait_for(job)
    assert snap["state"] == "done" and snap["error"] == "" and snap["message"] == "Finished."
    assert [i["entry"]["doi"] for i in snap["items"]] == ["10.1000/a1"]
    assert snap["plan"]["queries"] and snap["counts"]["found"] == 1 and any("No language model" in line for line in snap["log"])
    assert snap["request"]["prompt"] == "scan-to-BIM point clouds" and "ignored" not in job.params
    json.dumps(snap)
    assert bulk.get_job() is job and bulk.get_job(job.id) is job and bulk.get_job("nope") is None


def test_a_job_that_cannot_run_ends_as_failed_with_the_reason(no_jobs):
    snap = wait_for(bulk.start_job({"prompt": ""}))
    assert snap["state"] == "failed" and "Describe what to look for" in snap["error"]


def test_only_one_job_runs_at_a_time_and_it_can_be_stopped(indexes, model, no_jobs, monkeypatch):
    monkeypatch.setattr(bulk, "load_papers", lambda fill_defaults=False: [])
    entered, release, sent = threading.Event(), threading.Event(), []

    def slow(q, first, last, limit=25):
        sent.append(q)
        entered.set()
        release.wait(10)
        return [candidate()]

    monkeypatch.setitem(bulk.SOURCES, "crossref", slow)
    job = bulk.start_job({"queries": ["scan-to-BIM point clouds", "floor plan reconstruction"], "sources": ["crossref"]})
    assert entered.wait(10)
    with pytest.raises(bulk.BulkError):
        bulk.start_job({"prompt": "another"})
    job.cancel()
    release.set()
    snap = wait_for(job)
    assert snap["state"] == "cancelled" and snap["items"] == [] and model["calls"] == []
    assert sent == ["scan-to-BIM point clouds"]                      # the second query was never sent
    assert wait_for(bulk.start_job({"prompt": ""}))["state"] == "failed"          # and the next job may start


# ---- is the paper about what was asked for? -----------------------------------

def many(n, **fields):
    return [candidate(title=f"Scan-to-BIM point clouds of buildings with learning, part {i}", doi=f"10.1000/p{i}", **fields)
            for i in range(n)]


def test_a_paper_that_is_in_scope_but_not_about_the_request_is_set_aside_and_not_counted(indexes, model):
    indexes["crossref"] = many(8)
    for i in (0, 1, 2, 4, 6):                       # the best-ranked ones are about something else
        model[f"fit:Scan-to-BIM point clouds of buildings with learning, part {i}"] = (False, "about bridges")
    result = bulk.run("scan-to-BIM from point clouds", sources=["crossref"], max_papers=3, use_model=True,
                      papers=[], today=TODAY)
    assert result["plan"]["fit_check"] is True
    counts = result["counts"]
    assert counts["match"] == 3 and counts["off-request"] == 5 and counts["screened"] == 8
    assert len(model["calls"]) == 3                  # only papers about the request are classified
    assert {request for request, _ in model["asked"]} == {"scan-to-BIM from point clouds"}
    aside = [i for i in result["items"] if i["verdict"] == "off-request"]
    assert len(aside) == 5 and aside[0]["reason"] == "about bridges" and aside[0]["suggestion"] is None


def test_the_window_phrase_is_not_part_of_what_papers_are_compared_with(indexes, model):
    indexes["crossref"] = many(1)
    bulk.run("scan-to-BIM from point clouds, last 6 months", sources=["crossref"], use_model=True, papers=[], today=TODAY)
    assert model["asked"][0][0] == "scan-to-BIM from point clouds,"


def test_without_words_in_the_request_there_is_nothing_to_compare_with(indexes, model):
    indexes["crossref"] = many(2)
    result = bulk.run(subthemes=[FLOORPLAN], sources=["crossref"], use_model=True, papers=[], today=TODAY)
    assert result["plan"]["fit_check"] is False and model["asked"] == [] and result["counts"]["match"] == 2


def test_the_request_question_is_rationed_and_only_some_set_aside_papers_are_listed(indexes, model, monkeypatch):
    monkeypatch.setattr(bulk, "FIT_READS_MIN", 6)
    monkeypatch.setattr(bulk, "FIT_READS_FACTOR", 1)
    monkeypatch.setattr(bulk, "OFF_REQUEST_LISTED", 2)
    indexes["crossref"] = many(10)
    for i in range(10):
        model[f"fit:Scan-to-BIM point clouds of buildings with learning, part {i}"] = (False, "no")
    result = bulk.run("scan-to-BIM from point clouds", sources=["crossref"], max_papers=2, use_model=True,
                      papers=[], today=TODAY)
    assert len(model["asked"]) == 6 and model["calls"] == []
    assert result["counts"]["off-request"] == 6 and len(result["items"]) == 2 and result["counts"]["not_screened"] == 4


def test_a_request_question_that_fails_leaves_the_decision_to_the_classifier(indexes, model):
    indexes["crossref"] = many(1)
    model["fit:Scan-to-BIM point clouds of buildings with learning, part 0"] = llm.LLMError("timed out")
    result = bulk.run("scan-to-BIM from point clouds", sources=["crossref"], use_model=True, papers=[], today=TODAY)
    assert [i["verdict"] for i in result["items"]] == ["match"] and len(model["calls"]) == 1


@pytest.mark.parametrize("error", [TypeError("'NoneType' object is not subscriptable"), AttributeError("x"),
                                   ValueError("bad")])
def test_any_error_from_the_model_degrades_the_run_instead_of_failing_it(indexes, model, error):
    indexes["crossref"] = many(4)
    for i in range(4):
        model[f"Scan-to-BIM point clouds of buildings with learning, part {i}"] = error
    result = bulk.run(queries=["scan-to-BIM point clouds"], sources=["crossref"], max_papers=3, use_model=True,
                      papers=[], today=TODAY)
    assert len(model["calls"]) == 2 and result["counts"]["unscreened"] == 3


def test_ranking_goes_by_the_requests_words_not_the_planners(indexes, model, monkeypatch):
    monkeypatch.setattr(bulk, "plan_queries", lambda *a, **k: (["asset management investment analytics"], "model"))
    indexes["crossref"] = [
        candidate(title="Asset management and investment analytics for buildings with machine learning", doi="10.1000/g"),
        candidate(title="House price prediction from photos of buildings with deep learning", doi="10.1000/h"),
    ]
    result = bulk.run("house price prediction from photos", sources=["crossref"], use_model=True, papers=[], today=TODAY)
    assert [i["entry"]["doi"] for i in result["items"]] == ["10.1000/h", "10.1000/g"]


def test_plurals_and_british_spellings_still_match():
    words = bulk.keywords("occupant behaviour modelling in buildings")
    american = dict(candidate(title="Occupant behavior modeling for a building"), found_by=[{}])
    other = dict(candidate(title="Thermal comfort in offices", abstract="A survey."), found_by=[{}])
    assert bulk.relevance(american, words) > bulk.relevance(other, words)
    assert bulk.relevance(american, words) >= 10 * 2 * 4 / 4        # every word of the request is in the title


# ---- one paper, several records ------------------------------------------------

def found(source, **fields):
    return dict(candidate(source, **fields), found_by=[{"source": source, "query": "q"}])


def test_a_preprint_that_has_been_published_gets_the_journals_doi_venue_and_year(indexes, model):
    title = "Scan-to-BIM of indoor point clouds with graph networks"
    rows = [found("arxiv", title=title, doi="", arxiv_id="2602.00001", year="2026", publication_date="2026-02-03T00:00:00+00:00",
                  paper="https://arxiv.org/pdf/2602.00001.pdf", venue="arXiv preprint", preprint=True),
            found("crossref", title=title + ".", doi="10.1016/j.autcon.2027.1", year="2027", publication_date="",
                  abstract="", venue="Automation in Construction")]
    (one,) = bulk.merge_candidates(rows)
    assert one["key"] == "arxiv:2602.00001" and one["arxiv_id"] == "2602.00001"
    assert one["doi"] == "10.1016/j.autcon.2027.1" and one["venue"] == "Automation in Construction"
    assert one["year"] == "2027" and "publication_date" not in one and one["preprint"] is False
    assert one["paper"] == "https://arxiv.org/pdf/2602.00001.pdf" and one["provenance"]["doi"] == "registry"
    item = bulk.screen(one, [], set(), [], [], use_model=False)
    assert not any(w.startswith("Preprint") for w in item["warnings"])
    assert any("same title and first author" in w for w in item["warnings"])       # joined on less than an id: say so


@pytest.mark.parametrize("other", [
    {"authors": "Someone Else, Carl Gauss"},                        # same title, another first author
    {"arxiv_id": "", "doi": "10.1000/zz"},                           # two different DOIs
])
def test_the_same_title_alone_does_not_make_two_records_one_paper(other):
    title = "Digital twins for the operation of smart buildings"
    rows = [found("crossref", title=title, doi="10.1000/aa", abstract=""),
            found("openalex", **{"title": title, "doi": "10.1000/bb", "abstract": "Another paper's abstract.", **other})]
    merged = bulk.merge_candidates(rows)
    assert len(merged) == 2 and not merged[0].get("abstract")       # and no abstract moved across


def test_short_and_non_latin_titles_are_not_merged_or_kept():
    rows = [found("crossref", title="Digital Twins", doi="10.1000/a"), found("crossref", title="Digital twins", doi="10.1000/b"),
            found("crossref", title="基于BIM的施工进度管理研究", doi="10.1000/c"),
            found("crossref", title="Modélisation des bâtiments à énergie positive", doi="10.1000/d")]
    assert [c["doi"] for c in bulk.merge_candidates(rows)] == ["10.1000/a", "10.1000/b", "10.1000/d"]


def test_a_registry_record_with_a_borrowed_abstract_is_not_fetched_again(indexes, model, monkeypatch):
    indexes["crossref"] = [candidate(abstract="")]
    indexes["openalex"] = [candidate("openalex", abstract="An index abstract about buildings and learning.")]
    monkeypatch.setattr(bulk, "from_crossref", lambda doi: pytest.fail("fetched a record the registry already gave"))
    item = bulk.run(queries=["scan-to-BIM point clouds"], use_model=True, papers=[], today=TODAY)["items"][0]
    assert item["provenance"]["title"] == "registry" and item["provenance"]["abstract"] == "index"
    assert not any("No registry confirmed" in w for w in item["warnings"])


def test_preprints_on_other_servers_are_flagged_too(indexes, model):
    indexes["crossref"] = [candidate(doi="10.2139/ssrn.7574159", venue="SSRN Electronic Journal")]
    item = bulk.run(queries=["scan-to-BIM point clouds"], sources=["crossref"], use_model=True, papers=[],
                    today=TODAY)["items"][0]
    assert item["preprint"] and any(w.startswith("Preprint") for w in item["warnings"])


# ---- what the indexes are asked ---------------------------------------------------

@pytest.mark.parametrize("search, key, bound", [
    (bulk.search_crossref, "filter", "until-pub-date:"), (bulk.search_openalex, "filter", "to_publication_date:")])
def test_a_window_that_ends_today_has_no_upper_bound(monkeypatch, search, key, bound):
    """Journals date online-first articles to a future issue; an upper bound of today would hide them."""
    seen = []
    monkeypatch.setattr(bulk, "_get_json", lambda url, params, timeout=30: seen.append(params) or {})
    search("scan-to-BIM", date(2026, 1, 1), date.today())
    search("scan-to-BIM", date(2026, 1, 1), date(2026, 3, 31))
    assert bound not in seen[0][key] and f"{bound}2026-03-31" in seen[1][key]
    assert "2026-01-01" in seen[0][key] and "type:" in seen[0][key]


def test_records_in_other_languages_are_left_out(monkeypatch):
    monkeypatch.setattr(bulk, "_get_json", lambda url, params, timeout=30: {"message": {"items": [
        {"DOI": "10.1/ru", "title": ["Tsifrovye dvoiniki zdanii"], "author": [{"family": "Ivanov"}], "language": "ru",
         "issued": {"date-parts": [[2026]]}},
        {"DOI": "10.1/en", "title": ["Digital twins of buildings"], "author": [{"family": "Smith"}], "language": "en",
         "issued": {"date-parts": [[2026]]}},
        {"DOI": "10.1/none", "title": ["No language given"], "author": [{"family": "Lee"}], "issued": {"date-parts": [[2026]]}},
    ]}})
    assert [c["doi"] for c in bulk.search_crossref("q", date(2026, 1, 1), TODAY)] == ["10.1/en", "10.1/none"]


def test_openalex_tells_preprints_by_type_and_by_where_they_sit(monkeypatch):
    work = lambda doi, **extra: {"doi": f"https://doi.org/{doi}", "display_name": f"Paper {doi}", "publication_year": 2026,  # noqa: E731
                                 "authorships": [{"author": {"display_name": "Ada Byron"}}], "primary_location": {}, **extra}
    monkeypatch.setattr(bulk, "_get_json", lambda url, params, timeout=30: {"results": [
        work("10.1016/j.x.1", type="article"), work("10.21203/rs.3.rs-1/v1", type="article"),
        work("10.1000/r", type="preprint"),
        work("10.1000/z", type="article", primary_location={"source": {"type": "repository", "display_name": "Zenodo"}}),
        work("10.1000/es", type="article", language="es")]})
    got = bulk.search_openalex("q", date(2026, 1, 1), TODAY)
    assert [(c["doi"], c["preprint"]) for c in got] == [("10.1016/j.x.1", False), ("10.21203/rs.3.rs-1/v1", True),
                                                        ("10.1000/r", True), ("10.1000/z", True)]


class FakeArxivResult:
    def __init__(self, short_id, title, categories, journal_ref=None, comment=None, doi=None):
        from datetime import datetime, timezone
        self.title, self.summary, self.categories = title, "An abstract.", categories
        self.authors = [type("A", (), {"name": "Ada Byron"})()]
        self.published = datetime(2026, 10, 2, tzinfo=timezone.utc)
        self.journal_ref, self.comment, self.doi, self._id = journal_ref, comment, doi, short_id

    def get_short_id(self):
        return self._id


@pytest.fixture
def arxiv_api(monkeypatch):
    """Replace the arXiv client: records each query string and answers from a list of pages."""
    sent, pages, options = [], [], {}

    class Client:
        def results(self, search):
            sent.append(search.query)
            return iter(pages.pop(0) if pages else [])

    monkeypatch.setattr(bulk, "_ARXIV_CLIENT", None)
    monkeypatch.setattr(bulk, "arxiv_client", lambda **kwargs: options.update(kwargs) or Client())
    return sent, pages, options


def test_arxiv_is_asked_for_every_meaningful_word_within_the_window(arxiv_api):
    sent, pages, options = arxiv_api
    pages.append([FakeArxivResult("2610.00002v2", "CRAB:  Cuboids for\nAs-built BIM", ["cs.CV"], comment="Accepted at SIGGRAPH Asia"),
                  FakeArxivResult("2610.00003v1", "New Physics in b to s Processes", ["hep-ph"]),
                  FakeArxivResult("2610.00004v1", "Published already", ["cs.GR", "cs.CV"], journal_ref="ACM TOG 45(4)")])
    got = bulk.search_arxiv("QA/QC of BIM with deep learning", date(2026, 6, 1), date(2026, 12, 1))
    assert sent == ['all:"QA" AND all:"QC" AND all:"BIM" AND all:"deep" AND all:"learning" AND '
                    'submittedDate:[202606010000 TO 202612012359]']
    assert options["num_retries"] == 0 and options["delay_seconds"] >= 3        # one polite request per query
    assert [c["arxiv_id"] for c in got] == ["2610.00002", "2610.00004"]          # the physics paper is another field
    assert got[0]["title"] == "CRAB: Cuboids for As-built BIM" and got[0]["preprint"] and got[0]["note"] == "Accepted at SIGGRAPH Asia"
    assert got[1]["preprint"] is False and got[1]["venue"] == "ACM TOG 45(4)"


def test_an_arxiv_query_that_finds_nothing_is_tried_once_more_with_a_generic_word_less(arxiv_api):
    sent, pages, _ = arxiv_api
    pages += [[], [FakeArxivResult("2610.00005v1", "NeRF for as-built interiors", ["cs.CV"])]]
    got = bulk.search_arxiv("as-built modeling NeRF interior", date(2026, 6, 1), date(2026, 12, 1))
    assert len(sent) == 2 and 'all:"modeling"' not in sent[1]
    assert all(f'all:"{w}"' in sent[1] for w in ("as-built", "NeRF", "interior")) and len(got) == 1
    assert bulk.relaxed(["building", "energy", "rating", "predictive"]) == ["building", "energy", "rating"]
    assert bulk.relaxed(["heritage", "BIM"]) == []                             # two words are not relaxed further


def test_an_index_that_refuses_this_address_is_asked_once_and_named(indexes, model, monkeypatch):
    calls = []

    def refused(q, first, last, limit=25):
        calls.append(q)
        error = RuntimeError("Page request resulted in HTTP 403")
        error.status = 403
        raise error

    monkeypatch.setitem(bulk.SOURCES, "arxiv", refused)
    indexes["crossref"] = [candidate()]
    log = []
    result = bulk.run(queries=["scan-to-BIM point clouds", "floor plan reconstruction"], use_model=True, papers=[],
                      today=TODAY, report=lambda kind, **data: log.append(data.get("message", "")))
    assert len(calls) == 1 and result["counts"]["match"] == 1
    assert any("arXiv is refusing requests from this address" in line for line in log)


def test_arxiv_requests_cannot_wait_for_ever():
    import metadata
    client = metadata.arxiv_client(page_size=5)
    assert client._session.request.keywords == {"timeout": metadata.ARXIV_TIMEOUT} and client.page_size == 5


# ---- what the person typed, and stopping ---------------------------------------------

def test_a_one_word_query_of_ones_own_is_searched_as_typed(indexes, model):
    indexes["crossref"] = [candidate()]
    log = []
    result = bulk.run(queries=["HBIM", "  ", "scan-to-BIM", "HBIM"], sources=["crossref"], use_model=True, papers=[],
                      today=TODAY, report=lambda kind, **data: log.append(data.get("message", "")))
    assert result["plan"]["queries"] == ["HBIM", "scan-to-BIM"]
    assert any("1 of your queries" in line for line in log)


def test_own_queries_that_cannot_be_searched_are_named(indexes):
    with pytest.raises(bulk.BulkError, match=r"None of your own queries.*\(\)"):
        bulk.run(queries=["()", '""'], use_model=False, papers=[])


def test_a_year_that_is_part_of_the_topic_is_said_to_be_read_that_way(indexes, model):
    log = []
    result = bulk.run("retrofit of 1970 housing stock with machine learning", sources=["crossref"], use_model=False,
                      papers=[], today=TODAY, report=lambda kind, **data: log.append(data.get("message", "")))
    assert result["plan"]["window"]["source"] == "default"
    assert any("read as part of the topic" in line for line in log)


def test_stopping_during_the_search_is_reported_as_stopped_not_as_nothing_found(indexes, model, no_jobs, monkeypatch):
    monkeypatch.setattr(bulk, "load_papers", lambda fill_defaults=False: [])
    entered, release = threading.Event(), threading.Event()

    def slow(q, first, last, limit=25):
        entered.set()
        release.wait(10)
        return []                                                    # nothing had come back yet

    monkeypatch.setitem(bulk.SOURCES, "crossref", slow)
    job = bulk.start_job({"queries": ["scan-to-BIM point clouds"], "sources": ["crossref"]})
    assert entered.wait(10)
    job.cancel()
    release.set()
    snap = wait_for(job)
    assert snap["state"] == "cancelled" and snap["message"] == "Stopped."


# ---- registry text, and answers that ignore the schema ---------------------------------

def test_registry_markup_is_removed_without_changing_the_words():
    from metadata import crossref_entry, plain_text
    assert plain_text("Embodied CO<sub>2</sub> of 100 m<sup>2</sup> <i>n</i>-ZEB buildings") == "Embodied CO2 of 100 m2 n-ZEB buildings"
    assert plain_text("<jats:p>One.</jats:p><jats:p>Two <jats:italic>words</jats:italic>.</jats:p>") == "One. Two words."
    assert plain_text("Automated P&amp;amp;ID checking, &lt;10% error, a < b") == "Automated P&ID checking, <10% error, a < b"
    assert plain_text("An &lt;i&gt;n&lt;/i&gt;-ZEB") == "An n-ZEB"
    assert crossref_entry({"DOI": "10.1/X", "title": [], "author": []})["title"] == ""


def test_a_model_answer_that_is_not_what_was_asked_for_is_an_llm_error(monkeypatch):
    class Reply:
        def __init__(self, content):
            self.content = content

        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": self.content}}

    for var in ("XRAI_LLM_BASE_URL", "XRAI_LLM_MODEL", "OLLAMA_HOST"):
        monkeypatch.delenv(var, raising=False)
    for content in (None, "[1, 2]", "not json"):
        monkeypatch.setattr(llm.requests, "post", lambda *a, content=content, **k: Reply(content))
        with pytest.raises(llm.LLMError):
            llm.complete_json("s", "u", {"type": "object"})


def test_sanitize_survives_lists_that_hold_anything():
    out = classify.sanitize({"in_scope": True, "primary_category": ["x"], "type": {"a": 1}, "subthemes": [{"name": FLOORPLAN}, FLOORPLAN],
                             "tags": [["scan-to-BIM"], "scan-to-BIM", 3], "xr": "VR", "lifecycle": [None, "design"],
                             "evidence": "none"}, {"title": "T", "abstract": "x"})
    assert out["subthemes"] == [FLOORPLAN] and "scan-to-BIM" in out["tags"] and out["lifecycle"] == ["design"]
    assert out["primary_category"] == "" and out["type"] == "" and out["evidence"] == [] and out["xr"] == []


# ---- candidates prepared outside the editor, and saved results ------------------

def write_candidate(folder, pid, **fields):
    import database
    entry = make_paper(**{"id": pid, "title": f"Scan-to-BIM of indoor rooms, study {pid}", "arxiv_id": "",
                          "doi": f"10.1000/{pid}", "paper": f"https://doi.org/10.1000/{pid}", "bibtex": "", **fields})
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{pid}.yaml").write_text(database.dump_entry(entry), encoding="utf-8")
    return entry


@pytest.fixture
def saved_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(bulk, "SAVED_DIR", tmp_path / "saved")
    monkeypatch.setattr(bulk, "_JOBS", {})
    return tmp_path / "saved"


def test_a_folder_of_candidates_becomes_a_saved_result_the_editor_opens(tmp_path, saved_dir, monkeypatch):
    known = make_paper()
    monkeypatch.setattr(bulk, "load_papers", lambda fill_defaults=False: [known])
    write_candidate(tmp_path / "survey" / "papers", "byron2026one")
    write_candidate(tmp_path / "survey" / "papers", "byron2026two", abstract="")
    write_candidate(tmp_path / "survey" / "borderline", "byron2026three", year="2027")
    write_candidate(tmp_path / "survey" / "papers", "kerbl20233d", title=known["title"], doi="")    # already in
    (tmp_path / "survey" / "papers" / "broken.yaml").write_text("- not\n- a mapping\n")
    verdicts = tmp_path / "verdicts.jsonl"
    verdicts.write_text('{"id": "byron2026one", "verdict": "keep", "reason": "Scan-to-BIM of rooms (3.2)"}\n'
                        '{"id": "byron2026two", "verdict": "borderline", "reason": "no abstract", "changed": "tags: dropped x"}\n')
    index = tmp_path / "SURVEY.md"
    index.write_text("- **[T](u)** — Ada Byron et al. (2026). Automation in Construction, 12 cites, research. "
                     "Sub-themes 3.2. `papers/byron2026one.yaml`\n")

    result = bulk.queue_folder([(tmp_path / "survey" / "papers", "match"), (tmp_path / "survey" / "borderline", "borderline")],
                               title="Rough survey", verdicts=bulk._verdicts_from([verdicts]), index=index)
    assert result["items"] == 3 and result["counts"]["known"] == 1 and result["counts"]["invalid"] == 1

    snap = bulk.get_job().snapshot()                                # no job in memory: the latest saved one
    assert snap["kind"] == "folder" and snap["title"] == "Rough survey" and snap["state"] == "done"
    by_id = {i["entry"]["id"]: i for i in snap["items"]}
    one, two, three = by_id["byron2026one"], by_id["byron2026two"], by_id["byron2026three"]
    assert one["verdict"] == "match" and one["reason"] == "Scan-to-BIM of rooms (3.2)"
    assert one["venue"] == "Automation in Construction · 12 citations"
    assert one["suggestion"]["primary_category"] == "Reality Capture and Digital Twins" and one["suggestion"]["tags"]
    assert "primary_category" not in one["entry"] and "bibtex" not in one["entry"]      # facts only
    assert set(one["provenance"].values()) == {"survey"}
    assert two["verdict"] == "borderline"                           # the checking pass overrides the folder
    assert any(w.startswith("No abstract") for w in two["warnings"]) and any("dropped x" in w for w in two["warnings"])
    assert three["verdict"] == "borderline" and any(w.startswith("Year 2027") for w in three["warnings"])
    assert [i["verdict"] for i in snap["items"]] == ["match", "borderline", "borderline"]
    assert bulk.saved_results()[0] == {"id": result["id"], "title": "Rough survey", "saved": bulk.saved_results()[0]["saved"],
                                       "count": 3, "kind": "folder"}
    json.dumps(snap)


def test_a_finished_search_is_saved_and_found_again_after_a_restart(indexes, model, saved_dir, monkeypatch):
    monkeypatch.setattr(bulk, "load_papers", lambda fill_defaults=False: [])
    indexes["crossref"] = [candidate()]
    job = bulk.start_job({"queries": ["scan-to-BIM point clouds"], "sources": ["crossref"], "prompt": "scan to BIM"})
    assert wait_for(job)["state"] == "done"
    monkeypatch.setattr(bulk, "_JOBS", {})                          # the editor was restarted
    again = bulk.get_job(job.id).snapshot()
    assert again["id"] == job.id and again["title"] == "scan to BIM" and len(again["items"]) == 1
    assert bulk.get_job().id == job.id
    assert bulk.get_job("../../etc/passwd") is None and bulk.get_job("nope") is None


def test_queue_refuses_what_is_not_a_folder(tmp_path, saved_dir):
    with pytest.raises(bulk.BulkError, match="not a folder"):
        bulk.queue_folder([(tmp_path / "missing", "match")], title="x")
    assert bulk.queue_main([str(tmp_path / "missing")]) == 1


def test_queue_from_the_command_line_takes_globs_of_verdict_files(tmp_path, saved_dir):
    write_candidate(tmp_path / "survey" / "papers", "byron2026one")
    (tmp_path / "v1.jsonl").write_text('{"id": "byron2026one", "verdict": "borderline", "reason": "r"}\n')
    assert bulk.queue_main([str(tmp_path / "survey" / "papers"), "--title", "T", "--verdicts", str(tmp_path / "v*.jsonl")]) == 0
    (item,) = bulk.get_job().snapshot()["items"]
    assert item["verdict"] == "borderline" and item["reason"] == "r"
