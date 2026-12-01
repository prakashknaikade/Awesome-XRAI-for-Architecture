import json

import pytest

from bibtex_sync import extract_arxiv_id, extract_doi, generate_misc, rekey
from conftest import make_paper
from database import load_papers
from schema import SCHEMA_PATH, build_schema, render


# ---- schema --------------------------------------------------------------

def test_the_committed_schema_is_current():
    assert SCHEMA_PATH.read_text(encoding="utf-8") == render(), "run: python src/schema.py"


def test_every_paper_satisfies_the_schema():
    jsonschema = pytest.importorskip("jsonschema")
    validator = jsonschema.Draft202012Validator(build_schema())
    problems = [
        f"{paper['id']}: {error.message[:120]}"
        for paper in load_papers(fill_defaults=False)
        for error in validator.iter_errors(paper)
    ]
    assert problems == []


def test_the_schema_rejects_what_the_validator_rejects():
    jsonschema = pytest.importorskip("jsonschema")
    validator = jsonschema.Draft202012Validator(build_schema())
    assert list(validator.iter_errors(make_paper())) == []
    for change in ({"tags": ["Gausian Splating"]}, {"primary_category": "Computer Vision"},
                   {"id": "Kerbl2023"}, {"venue": "SIGGRAPH"}, {"paper": "javascript:alert(1)"}):
        assert list(validator.iter_errors(make_paper(**change))), change


def test_the_schema_is_plain_json():
    assert json.loads(render())["additionalProperties"] is False


# ---- identifiers read off a URL -------------------------------------------

@pytest.mark.parametrize("url, doi", [
    ("https://doi.org/10.1016/j.autcon.2015.04.013", "10.1016/j.autcon.2015.04.013"),
    ("https://dl.acm.org/doi/pdf/10.1145/3304181.3304198", "10.1145/3304181.3304198"),
    # MDPI: the URL has the ISSN, the DOI has a journal code.
    ("https://www.mdpi.com/2075-5309/14/7/2137", "10.3390/buildings14072137"),
    ("https://www.mdpi.com/2071-1050/13/8/4496", "10.3390/su13084496"),
    ("https://www.mdpi.com/1424-8220/25/1/59", "10.3390/s25010059"),
    # An MDPI journal we have no code for: no DOI, rather than a made-up one.
    ("https://www.mdpi.com/9999-9999/1/2/3", None),
    ("https://www.nature.com/articles/s41598-023-12345-6", "10.1038/s41598-023-12345-6"),
    # Heritage Science kept its Springer prefix for pre-2025 articles.
    ("https://www.nature.com/articles/s40494-021-00561-w", "10.1186/s40494-021-00561-w"),
    ("https://www.sciencedirect.com/science/article/pii/S0926580515000990", None),
    ("", None),
])
def test_extract_doi(url, doi):
    assert extract_doi(url) == doi


@pytest.mark.parametrize("url, arxiv_id", [
    ("https://arxiv.org/pdf/2308.04079.pdf", "2308.04079"),
    ("https://arxiv.org/abs/2308.04079v2", "2308.04079"),
    ("https://example.org/2308.04079", None),
])
def test_extract_arxiv_id(url, arxiv_id):
    assert extract_arxiv_id(url) == arxiv_id


# ---- citations -----------------------------------------------------------

def test_rekey_changes_only_the_citation_key():
    entry = "@article{Old_Key-2020,\n  title = {A {B}IM study},   \n  year = {2020}\n}"
    assert rekey(entry, "smith2020a") == "@article{smith2020a,\n  title = {A {B}IM study},\n  year = {2020}\n}"


def test_a_generated_citation_is_keyed_by_the_id_and_escaped():
    bibtex = generate_misc(make_paper(title="Cost & value: 100% of BIM_models"))
    assert bibtex.startswith("@misc{kerbl20233d,")
    assert r"Cost \& value: 100\% of BIM\_models" in bibtex
    assert bibtex.count("{") == bibtex.count("}")
