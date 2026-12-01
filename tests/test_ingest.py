"""Smart import and classification suggestions, without network or a model."""
import subprocess

import pytest

import classify
import ingest
import llm
from conftest import make_paper
from database import REPO_ROOT


# ---- the model's answer is never trusted as-is ---------------------------

def test_sanitize_keeps_only_known_labels_and_verbatim_quotes():
    entry = {"title": "Scan-to-BIM from point clouds", "abstract": "We convert indoor point clouds into BIM models."}
    raw = {
        "in_scope": True, "scope_reason": "buildings + AI",
        "primary_category": "Reality Capture and Digital Twins",
        "subthemes": ["Floorplan Reconstruction and Parameterization", "Made Up Theme", "Geometric 3D Reconstruction"],
        "type": "research",
        "tags": ["point clouds", "scan-to-BIM", "Hallucinated Tag", "point clouds"],
        "xr": ["none", "VR"], "lifecycle": ["operation", "sometime"],
        "evidence": [{"label": "theme", "quote": "convert indoor point clouds into BIM"},
                     {"label": "made up", "quote": "we evaluate on 500 buildings in Denmark"}],
    }
    out = classify.sanitize(raw, entry)
    assert out["subthemes"] == ["Geometric 3D Reconstruction", "Floorplan Reconstruction and Parameterization"]
    assert "Hallucinated Tag" not in out["tags"] and out["tags"].count("point clouds") == 1
    # a fine tag brings its group label, as the house style requires
    assert {"3D Reconstruction", "Floor Plan Reconstruction and Parametrization"} <= set(out["tags"])
    assert out["xr"] == ["VR"] and out["lifecycle"] == ["operation"]
    assert [e["label"] for e in out["evidence"]] == ["theme"] and out["dropped_quotes"] == 1


def test_sanitize_blanks_an_unknown_theme_or_type():
    out = classify.sanitize({"primary_category": "Robotics", "type": "essay"}, {"abstract": "x"})
    assert out["primary_category"] == "" and out["type"] == ""


def test_examples_exclude_the_paper_itself():
    papers = [make_paper(), make_paper(id="other2024x", title="Gaussian splatting for buildings")]
    picked = classify.similar_entries(make_paper(), papers)
    assert [p["id"] for p in picked] == ["other2024x"]


def test_suggest_feeds_the_model_and_sanitizes(monkeypatch):
    seen = {}

    def fake(system, user, schema, model=None):
        seen["system"], seen["user"] = system, user
        return {"in_scope": True, "scope_reason": "ok", "primary_category": "Reality Capture and Digital Twins",
                "subthemes": ["Geometric 3D Reconstruction"], "type": "research", "tags": ["3DGS"],
                "xr": [], "lifecycle": [], "evidence": []}

    monkeypatch.setattr(classify, "complete_json", fake)
    out = classify.suggest({"title": "T", "abstract": "Radiance fields for rooms."}, [make_paper()])
    assert out["tags"] == ["3D Reconstruction", "3DGS"]
    assert "Generative Design and Design Space Exploration" in seen["system"]   # the taxonomy is in the prompt
    assert "Classification: {" in seen["user"]                                   # examples are shown as JSON


def test_suggest_needs_an_abstract():
    with pytest.raises(ValueError):
        classify.suggest({"title": "T", "abstract": ""}, [])


# ---- reading pages and PDFs ----------------------------------------------

def test_page_metadata_reads_highwire_tags():
    html = """<html><head>
      <meta name="citation_title" content="Automated Scan-to-BIM">
      <meta name="citation_author" content="Mahmoud, Mostafa">
      <meta name="citation_author" content="Wu Chen">
      <meta name="citation_publication_date" content="2025/03/14">
      <meta name="citation_doi" content="10.1016/j.autcon.2025.106000">
      <meta name="citation_pdf_url" content="https://example.org/a.pdf">
    </head></html>"""
    meta = ingest.page_metadata(html)
    assert meta == {"title": "Automated Scan-to-BIM", "authors": "Mostafa Mahmoud, Wu Chen", "year": "2025",
                    "doi": "10.1016/j.autcon.2025.106000", "pdf_url": "https://example.org/a.pdf"}


def test_appears_in_tolerates_extraction_noise_but_not_invention():
    document = ("Abstract\nMonocular depth estima-\ntion is a fundamental com-   puter vision task. Recov-\n"
                "ering 3D depth from a single image is geometrically ill-posed and requires scene understanding.")
    assert ingest.appears_in("Monocular depth estimation is a fundamental computer vision task. Recovering 3D "
                             "depth from a single image is geometrically ill-posed", document)
    assert not ingest.appears_in("We propose a novel transformer for depth estimation that outperforms all "
                                 "prior work on every benchmark", document)


def test_model_facts_from_a_pdf_lose_an_abstract_that_is_not_in_it(monkeypatch):
    monkeypatch.setattr(llm, "complete_json", lambda *a, **k: {
        "title": "Real Title", "authors": ["Ann Lee"], "year": "2024",
        "abstract": "An abstract the model wrote itself, which appears nowhere in the document text at all."})
    out = ingest.facts_from_pdf_text("Real Title\nAnn Lee\nAbstract\nSomething else entirely is written here.")
    assert out == {"title": "Real Title", "authors": "Ann Lee", "year": "2024"}


def test_ingest_prefers_the_registry_and_records_provenance(monkeypatch):
    monkeypatch.setattr(ingest, "draft_entry", lambda source, taken=(): {
        "id": "x", "title": "A Paper", "authors": "Zoe Quuxley", "year": "2024", "abstract": "Text.",
        "paper": "https://arxiv.org/pdf/2401.00001.pdf", "arxiv_id": "2401.00001"})
    result = ingest.ingest("2401.00001", classify=False)
    assert result["entry"]["id"] == "quuxley2024a"
    assert set(result["provenance"].values()) == {"registry"}
    assert result["duplicates"] == [] and result["suggestion"] is None


def test_ingest_reports_an_existing_paper(monkeypatch):
    monkeypatch.setattr(ingest, "draft_entry", lambda source, taken=(): {
        "title": "3D Gaussian Splatting for Real-Time Radiance Field Rendering", "authors": "Bernhard Kerbl",
        "year": "2023", "abstract": "x", "arxiv_id": "2308.04079"})
    result = ingest.ingest("2308.04079", classify=False)
    assert [d["id"] for d in result["duplicates"]] == ["kerbl20233d"]


# ---- configuration -------------------------------------------------------

def test_llm_defaults_to_local_ollama(monkeypatch):
    for var in ("XRAI_LLM_BASE_URL", "XRAI_LLM_MODEL", "OLLAMA_HOST"):
        monkeypatch.delenv(var, raising=False)
    cfg = llm.settings()
    assert cfg["mode"] == "ollama" and cfg["url"] == "http://localhost:11434" and cfg["model"] == llm.DEFAULT_MODEL


def test_llm_can_point_at_any_openai_compatible_endpoint(monkeypatch):
    monkeypatch.setenv("XRAI_LLM_BASE_URL", "https://openrouter.ai/api/v1/")
    monkeypatch.setenv("XRAI_LLM_MODEL", "some/model")
    cfg = llm.settings()
    assert cfg == {"model": "some/model", "mode": "openai", "url": "https://openrouter.ai/api/v1", "api_key": ""}


# ---- proposing a pull request --------------------------------------------

def test_propose_commits_only_the_paper_on_a_new_branch_without_touching_the_checkout(tmp_path, monkeypatch):
    import propose
    # A throwaway clone, so the real repository and its remote are untouched.
    clone = tmp_path / "repo"
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(REPO_ROOT), str(clone)], check=True)
    subprocess.run(["git", "-C", str(clone), "config", "user.email", "t@example.org"], check=True)
    subprocess.run(["git", "-C", str(clone), "config", "user.name", "t"], check=True)
    import database
    monkeypatch.setattr(propose, "REPO_ROOT", clone)
    monkeypatch.setattr(propose, "DATA_DIR", clone / "data" / "papers")
    monkeypatch.setattr(propose, "load_papers",
                        lambda fill_defaults=False: database.load_papers(clone / "data" / "papers", fill_defaults=False))

    entry = make_paper(id="new2026paper", title="A new paper", arxiv_id="2601.00001", paper="https://example.org/n",
                       bibtex="@misc{new2026paper, title={x}}")
    database.write_paper(entry, clone / "data" / "papers")
    (clone / "README.md").write_text("an unrelated local edit\n")
    before = subprocess.run(["git", "-C", str(clone), "status", "--porcelain"], capture_output=True, text=True).stdout

    real_branches = subprocess.run(["git", "-C", str(REPO_ROOT), "branch", "--list", "add/*"],
                                   capture_output=True, text=True).stdout
    result = propose.propose(["new2026paper"], push=False)
    # Nothing may happen in the real repository.
    assert subprocess.run(["git", "-C", str(REPO_ROOT), "branch", "--list", "add/*"],
                          capture_output=True, text=True).stdout == real_branches

    assert result["branch"] == "add/new2026paper"
    assert result["files"] == ["data/papers/new2026paper.yaml"]
    after = subprocess.run(["git", "-C", str(clone), "status", "--porcelain"], capture_output=True, text=True).stdout
    assert after == before   # the checkout, including the unrelated edit, is untouched
    log = subprocess.run(["git", "-C", str(clone), "log", "-1", "--format=%s", "add/new2026paper"],
                         capture_output=True, text=True).stdout
    assert log.startswith("Add new2026paper")
