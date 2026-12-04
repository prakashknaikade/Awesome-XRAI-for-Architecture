"""Shared fixtures. `src/` is put on the import path by pyproject.toml."""
import pytest


def make_paper(**overrides) -> dict:
    """A minimal entry that passes every check."""
    paper = {
        "id": "kerbl20233d",
        "title": "3D Gaussian Splatting for Real-Time Radiance Field Rendering",
        "authors": "Bernhard Kerbl, Georgios Kopanas, Thomas Leimkühler, George Drettakis",
        "year": "2023",
        "primary_category": "Reality Capture and Digital Twins",
        "subthemes": ["Geometric 3D Reconstruction"],
        "type": "research",
        "tags": ["3D Reconstruction", "3DGS"],
        "abstract": "Radiance field methods have recently revolutionized novel-view synthesis.",
        "paper": "https://arxiv.org/pdf/2308.04079.pdf",
        "arxiv_id": "2308.04079",
        "bibtex": "@misc{kerbl20233d,\n  title = {3D Gaussian Splatting},\n  year = {2023}\n}",
    }
    paper.update(overrides)
    return paper


@pytest.fixture
def paper():
    return make_paper()


@pytest.fixture(autouse=True)
def _saved_results_elsewhere(tmp_path, monkeypatch):
    """Finished bulk-import searches are saved to disk; never into the real checkout during tests."""
    import bulk_import
    monkeypatch.setattr(bulk_import, "SAVED_DIR", tmp_path / "saved-bulk")
    try:
        from src import bulk_import as served          # the copy the editor server imports
    except ImportError:
        return
    monkeypatch.setattr(served, "SAVED_DIR", tmp_path / "saved-bulk")
