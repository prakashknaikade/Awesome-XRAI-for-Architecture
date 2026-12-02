import pytest

from conftest import make_paper
from database import read_database
from taxonomy import PRIMARY_CATEGORIES
from validate_yaml import validate_structure


def errors_for(*papers):
    return validate_structure(list(papers))


def test_the_real_database_is_valid():
    papers, file_problems = read_database()
    assert len(papers) > 200
    assert validate_structure(papers, file_problems) == []


def test_a_good_entry_passes(paper):
    assert errors_for(paper) == []


@pytest.mark.parametrize("change, expected", [
    ({"tags": ["3D Reconstruction", "Gausian Splating"]}, "not in src/taxonomy.py"),
    ({"subthemes": []}, "at least one sub-theme"),
    ({"subthemes": ["3D Reconstruction"]}, "sub-theme(s) not in src/taxonomy.py"),
    ({"subthemes": ["Geometric 3D Reconstruction"] * 2}, "repeated sub-theme"),
    ({"type": ""}, "missing required field 'type'"),
    ({"type": "survey"}, "is not one of"),
    ({"in_survey": "yes"}, "in_survey must be true or false"),
    ({"tags": []}, "at least one tag"),
    ({"tags": ["3DGS", "3DGS"]}, "repeated tag"),
    ({"primary_category": "Computer Vision"}, "is not one of the themes"),
    ({"abstract": "  "}, "missing required field 'abstract'"),
    ({"paper": ""}, "missing required field 'paper'"),
    ({"year": "23"}, "not a four-digit year"),
    ({"year": "1066"}, "not a four-digit year"),
    ({"paper": "javascript:alert(1)"}, "must be a single http(s) URL"),
    ({"code": "github.com/x/y"}, "must be a single http(s) URL"),
    ({"doi": "https://doi.org/10.1145/3592433"}, "bare identifier"),
    ({"arxiv_id": "2308.04079v2"}, "no version suffix"),
    ({"thumbnail": "../secret.png"}, "under assets/thumbnails/"),
    ({"aliases": "0a1b2c3d"}, "list of former ids"),
    ({"aliases": ["a/b"]}, "list of former ids"),
    ({"venue": "SIGGRAPH"}, "unknown field(s) ['venue']"),
    ({"bibtex": ""}, "no bibtex entry"),
    ({"bibtex": "not bibtex"}, "not a well-formed entry"),
    ({"bibtex": "@misc{someoneelse2023, title={x}}"}, "citation key is 'someoneelse2023'"),
    ({"bibtex": "@misc{kerbl20233d, title={x}"}, "unbalanced braces"),
    ({"title": "3D Gaussian Splatting for Real-Time Radiance\b Field Rendering"}, "title contains a control character (U+0008)"),
    ({"tags": ["3DGS", "BIM\x00"]}, "tags contains a control character (U+0000)"),
])
def test_a_broken_entry_is_reported(change, expected):
    errors = errors_for(make_paper(**change))
    assert any(expected in e for e in errors), errors


@pytest.mark.parametrize("bad_id", ["Kerbl2023", "müller2022instant", "kerbl-2023"])
def test_ids_are_lowercase_ascii(bad_id):
    bibtex = f"@misc{{{bad_id}, title={{x}}}}"
    errors = errors_for(make_paper(id=bad_id, bibtex=bibtex))
    assert any("lowercase ASCII" in e for e in errors), errors


def test_the_retired_real_estate_category_is_rejected():
    retired = "Sustainable Real Estate Valuation and Economics"
    assert retired not in PRIMARY_CATEGORIES and len(PRIMARY_CATEGORIES) == 6
    assert any("is not one of the themes" in e for e in errors_for(make_paper(primary_category=retired)))


def test_a_misspelt_tag_cannot_vouch_for_itself():
    # The old validator accepted any tag already present in the database,
    # which included the entry under test.
    a = make_paper(tags=["Gausian Splating"])
    b = make_paper(id="other2024x", title="Another", paper="https://example.org/b", arxiv_id=None,
                   bibtex="@misc{other2024x, title={x}}", tags=["Gausian Splating"])
    assert sum("not in src/taxonomy.py" in e for e in errors_for(a, b)) == 2


def second(**overrides):
    base = dict(id="other2024x", title="A different paper", paper="https://example.org/other",
                arxiv_id=None, bibtex="@misc{other2024x, title={x}}")
    base.update(overrides)
    return make_paper(**base)


@pytest.mark.parametrize("overrides, label", [
    ({"title": "3D gaussian splatting for real-time radiance field rendering!"}, "same title"),
    ({"paper": "http://www.arxiv.org/pdf/2308.04079"}, "same paper URL"),
    ({"arxiv_id": "2308.04079"}, "same arXiv id"),
])
def test_the_same_paper_twice_is_reported(overrides, label):
    errors = errors_for(make_paper(), second(**overrides))
    assert any(label in e for e in errors), errors


def test_the_same_doi_twice_is_reported():
    errors = errors_for(make_paper(doi="10.1145/3592433"), second(doi="10.1145/3592433"))
    assert any("same DOI" in e for e in errors), errors


def test_two_different_papers_are_fine():
    assert errors_for(make_paper(), second()) == []


def test_an_alias_cannot_shadow_a_live_paper():
    errors = errors_for(make_paper(), second(aliases=["kerbl20233d"]))
    assert any("is the id of another paper" in e for e in errors), errors


def test_an_alias_belongs_to_one_paper():
    errors = errors_for(make_paper(aliases=["0a1b2c3d"]), second(aliases=["0a1b2c3d"]))
    assert any("already claimed" in e for e in errors), errors


def test_file_level_problems_are_passed_through():
    assert validate_structure([], ["papers/x.yaml: not valid YAML"]) == ["papers/x.yaml: not valid YAML"]


def test_a_subtheme_outside_the_papers_theme_is_allowed_but_flagged():
    from validate_yaml import classification_warnings
    entry = make_paper(subthemes=["Quality Control and Validation"])
    assert errors_for(entry) == []
    assert "Is the theme right?" in classification_warnings([entry])[0]
    assert classification_warnings([make_paper(subthemes=["Geometric 3D Reconstruction",
                                                          "Quality Control and Validation"])]) == []


def test_a_thumbnail_must_be_a_file_directly_under_its_directory(paper):
    from validate_yaml import validate_structure
    assert validate_structure([{**paper, "thumbnail": "assets/thumbnails/kerbl20233d.jpg"}]) == []
    for climbing in ("assets/thumbnails/../../README.md", "assets/thumbnails/sub/x.jpg", "assets/thumbnails/.hidden",
                     "/etc/hostname", "assets/thumbnails/"):
        errors = validate_structure([{**paper, "thumbnail": climbing}])
        assert any("thumbnail must be a file directly under" in e for e in errors), climbing
