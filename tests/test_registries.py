"""Registry fallbacks: polite HTTP, abstract lookups, arXiv standing in, provenance. No network."""
import pytest
import requests

import metadata
import registries

LONG = "Point clouds of existing buildings are turned into BIM models by a learned pipeline. " * 3


class FakeResponse:
    def __init__(self, status=200, data=None, headers=None):
        self.status_code, self._data, self.headers = status, data, headers or {}

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(registries, "PACE", {})
    monkeypatch.setattr(registries.time, "sleep", lambda s: None)
    for key in ("OPENALEX_API_KEY", "S2_API_KEY", "ELSEVIER_API_KEY", "XRAI_CONTACT_EMAIL"):
        monkeypatch.delenv(key, raising=False)


def serve(monkeypatch, handler):
    """Route requests.get/post to handler(method, url, params, headers, json) -> FakeResponse."""
    calls = []

    def get(url, params=None, headers=None, timeout=None):
        calls.append(("GET", url, params, headers))
        return handler("GET", url, params or {}, headers or {}, None)

    def post(url, params=None, headers=None, json=None, timeout=None):
        calls.append(("POST", url, params, headers))
        return handler("POST", url, params or {}, headers or {}, json)

    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(requests, "post", post)
    return calls


# ---- get_json -----------------------------------------------------------------

def test_get_json_retries_when_busy_then_succeeds(monkeypatch):
    answers = iter([FakeResponse(429, headers={"Retry-After": "2"}), FakeResponse(503), FakeResponse(200, {"ok": 1})])
    calls = serve(monkeypatch, lambda *a: next(answers))
    assert registries.get_json("https://api.crossref.org/works/x") == {"ok": 1}
    assert len(calls) == 3


def test_get_json_gives_up_with_the_status(monkeypatch):
    serve(monkeypatch, lambda *a: FakeResponse(429))
    with pytest.raises(registries.RegistryError) as err:
        registries.get_json("https://api.crossref.org/works/x")
    assert err.value.status == 429


def test_get_json_does_not_retry_a_missing_record(monkeypatch):
    calls = serve(monkeypatch, lambda *a: FakeResponse(404))
    with pytest.raises(registries.RegistryError) as err:
        registries.get_json("https://api.crossref.org/works/x")
    assert err.value.status == 404 and len(calls) == 1


def test_get_json_survives_a_dropped_connection(monkeypatch):
    state = {"n": 0}

    def handler(*a):
        state["n"] += 1
        if state["n"] == 1:
            raise requests.ConnectionError("reset")
        return FakeResponse(200, {"ok": 1})
    serve(monkeypatch, handler)
    assert registries.get_json("https://api.openalex.org/works/x") == {"ok": 1}


# ---- the registries -------------------------------------------------------------

def test_openalex_abstract_rebuilds_the_inverted_index_and_sends_the_key(monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", "oa-key")
    calls = serve(monkeypatch, lambda *a: FakeResponse(200, {"abstract_inverted_index": {
        "Abstract": [0], "Buildings": [1], "are": [2], "scanned.": [3]}}))
    assert registries.openalex_abstract(doi="10.1016/j.autcon.2024.1") == "Buildings are scanned."
    assert calls[0][1].endswith("/works/doi:10.1016/j.autcon.2024.1")
    assert calls[0][2]["api_key"] == "oa-key"


def test_openalex_abstract_for_an_arxiv_paper_uses_its_datacite_doi(monkeypatch):
    calls = serve(monkeypatch, lambda *a: FakeResponse(200, {"abstract_inverted_index": None}))
    assert registries.openalex_abstract(arxiv_id="2308.04079") == ""
    assert calls[0][1].endswith("doi:10.48550/arXiv.2308.04079")
    assert "api_key" not in calls[0][2]


def test_semantic_scholar_record_becomes_entry_fields(monkeypatch):
    monkeypatch.setenv("S2_API_KEY", "s2-key")
    calls = serve(monkeypatch, lambda *a: FakeResponse(200, {
        "title": "Scan to <i>BIM</i>", "authors": [{"name": "Ann Lee"}, {"name": "Bo Chen"}], "year": 2024,
        "publicationDate": "2024-03-05", "abstract": "Abstract: " + LONG,
        "externalIds": {"ArXiv": "2403.00001", "DOI": "10.48550/arXiv.2403.00001"}}))
    facts = registries.semantic_scholar(arxiv_id="2403.00001")
    assert calls[0][1].endswith("/paper/ARXIV:2403.00001") and calls[0][3]["x-api-key"] == "s2-key"
    assert facts["title"] == "Scan to BIM" and facts["authors"] == "Ann Lee, Bo Chen"
    assert facts["year"] == "2024" and facts["publication_date"] == "2024-03-05"
    assert facts["arxiv_id"] == "2403.00001" and "doi" not in facts      # the arXiv DataCite DOI is not a DOI to keep
    assert facts["abstract"].startswith("Point clouds")
    assert facts["paper"] == "https://arxiv.org/pdf/2403.00001.pdf"


def test_semantic_scholar_unreachable_is_empty(monkeypatch):
    serve(monkeypatch, lambda *a: FakeResponse(429))
    assert registries.semantic_scholar(doi="10.1/x") == {}


def test_elsevier_needs_a_key_and_an_elsevier_doi(monkeypatch):
    calls = serve(monkeypatch, lambda *a: FakeResponse(200, {
        "full-text-retrieval-response": {"coredata": {"dc:description": "Abstract " + LONG}}}))
    assert registries.elsevier_abstract("10.1016/j.autcon.2024.1") == ""       # no key
    monkeypatch.setenv("ELSEVIER_API_KEY", "els-key")
    assert registries.elsevier_abstract("10.1145/123") == ""                    # not Elsevier
    assert calls == []
    assert registries.elsevier_abstract("10.1016/j.autcon.2024.1").startswith("Point clouds")
    assert calls[0][3]["X-ELS-APIKey"] == "els-key"


def test_find_abstract_takes_the_first_registry_with_a_real_abstract(monkeypatch):
    monkeypatch.setattr(registries, "ABSTRACT_SOURCES", (
        ("OpenAlex", lambda doi, ax: "No abstract available."),     # a stub, too short
        ("Semantic Scholar", lambda doi, ax: (_ for _ in ()).throw(RuntimeError("boom"))),
        ("Elsevier", lambda doi, ax: LONG),
    ))
    assert registries.find_abstract("10.1016/x") == (LONG, "Elsevier")


def test_find_abstract_with_nothing_anywhere(monkeypatch):
    monkeypatch.setattr(registries, "ABSTRACT_SOURCES", (("OpenAlex", lambda doi, ax: ""),))
    assert registries.find_abstract("10.1/x") == ("", "")


# ---- metadata: drafting with the fallbacks -------------------------------------

CROSSREF = {"message": {"title": ["Learning Scan-to-BIM"], "author": [{"given": "Ann", "family": "Lee"}],
                        "published": {"date-parts": [[2024, 3, 5]]}, "URL": "https://doi.org/10.1016/j.x.2024.1"}}


def test_draft_entry_fills_a_missing_abstract_and_says_where_from(monkeypatch):
    serve(monkeypatch, lambda *a: FakeResponse(200, CROSSREF))
    monkeypatch.setattr(registries, "find_abstract", lambda doi, ax: (LONG, "OpenAlex"))
    sources = {}
    e = metadata.draft_entry("10.1016/j.x.2024.1", sources=sources)
    assert e["abstract"] == LONG and e["id"] == "lee2024learning"
    assert sources == {"facts": "Crossref", "abstract": "OpenAlex"}


def test_draft_entry_without_fallback_leaves_the_abstract_out(monkeypatch):
    serve(monkeypatch, lambda *a: FakeResponse(200, CROSSREF))
    monkeypatch.setattr(registries, "find_abstract", lambda doi, ax: pytest.fail("should not be asked"))
    e = metadata.draft_entry("10.1016/j.x.2024.1", fill_abstract=False)
    assert not e["abstract"]


def test_crossref_404_and_busy_become_metadata_errors(monkeypatch):
    serve(monkeypatch, lambda *a: FakeResponse(404))
    with pytest.raises(metadata.MetadataError, match="no record"):
        metadata.from_crossref("10.1/missing")
    serve(monkeypatch, lambda *a: FakeResponse(429))
    with pytest.raises(metadata.MetadataError, match="429"):
        metadata.from_crossref("10.1/busy")


def test_semantic_scholar_stands_in_when_arxiv_refuses(monkeypatch):
    class Blocked:
        def results(self, search):
            raise RuntimeError("Page request resulted in HTTP 403")
    monkeypatch.setattr(metadata, "arxiv_client", lambda **kw: Blocked())
    monkeypatch.setattr(registries, "semantic_scholar", lambda doi="", arxiv_id="": {
        "title": "Gaussian Rooms", "authors": "Ann Lee", "year": "2025", "abstract": LONG,
        "arxiv_id": arxiv_id, "paper": f"https://arxiv.org/pdf/{arxiv_id}.pdf"})
    sources = {}
    e = metadata.draft_entry("2501.00001", sources=sources)
    assert e["title"] == "Gaussian Rooms" and e["arxiv_id"] == "2501.00001"
    assert sources == {"facts": "Semantic Scholar", "abstract": "Semantic Scholar"}


def test_arxiv_refusing_and_no_stand_in_is_a_clear_error(monkeypatch):
    class Blocked:
        def results(self, search):
            raise RuntimeError("HTTP 403")
    monkeypatch.setattr(metadata, "arxiv_client", lambda **kw: Blocked())
    monkeypatch.setattr(registries, "semantic_scholar", lambda doi="", arxiv_id="": {})
    with pytest.raises(metadata.MetadataError, match="could not be reached"):
        metadata.from_arxiv("2501.00001")
