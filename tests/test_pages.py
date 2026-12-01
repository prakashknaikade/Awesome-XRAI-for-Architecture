from conftest import make_paper
import pages


def test_related_papers_prefer_shared_subthemes_and_skip_self():
    me = make_paper()
    close = make_paper(id="close2024a", tags=["3D Reconstruction", "3DGS"])
    far = make_paper(id="far2024a", subthemes=["Quality Control and Validation"], tags=["BIM"])
    assert [p["id"] for p in pages.related_papers(me, [me, close, far])] == ["close2024a"]


def test_heatmap_has_a_row_per_subtheme():
    html = pages.subtheme_heatmap([make_paper(year="2024")])
    assert html.count("<tr>") == 16 and "2024" in html


def test_correction_link_points_at_the_entry_file():
    assert "/edit/main/data/papers/kerbl20233d.yaml" in pages.correction_html(make_paper())
