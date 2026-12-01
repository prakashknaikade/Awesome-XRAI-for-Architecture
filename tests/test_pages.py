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


# ---- theme pages -----------------------------------------------------------

def theme_page(tmp_path, entries, name="reality-capture-and-digital-twins"):
    pages.generate_theme_pages(entries, tmp_path, "", "", "https://example.org/")
    return (tmp_path / "themes" / f"{name}.html").read_text(encoding="utf-8")


def test_theme_pages_list_newest_year_first_then_a_to_z(tmp_path):
    entries = [make_paper(id="b2024b", title="Beta", year="2024"),
               make_paper(id="z2025z", title="zeta", year="2025"),
               make_paper(id="a2024a", title="alpha", year="2024"),
               make_paper(id="a2025a", title="Alpha", year="2025")]
    page = theme_page(tmp_path, entries)
    order = sorted(("a2025a", "z2025z", "a2024a", "b2024b"), key=lambda pid: page.index(f"papers/{pid}.html"))
    assert order == ["a2025a", "z2025z", "a2024a", "b2024b"]


def test_a_paper_outside_the_survey_is_not_said_to_be_newer_than_it(tmp_path):
    # in_survey means "cited in v1"; many uncited entries were added before it.
    page = theme_page(tmp_path, [make_paper(added_date="2025-09-21T17:46:54"),
                                 make_paper(id="cited2020x", in_survey=True)])
    assert "added after the survey" not in page
    assert page.count("not cited in survey v1") == 1


def test_the_type_summary_is_escaped(tmp_path):
    page = theme_page(tmp_path, [make_paper(type="<img src=x onerror=alert(1)>")])
    assert "<img src=x" not in page


def test_the_subtheme_link_is_url_encoded(tmp_path):
    page = theme_page(tmp_path, [make_paper()])
    assert 'href="../index.html?subtheme=Geometric%203D%20Reconstruction"' in page


def test_flags_use_a_colour_that_has_a_dark_value(tmp_path):
    # --tag-bg is only defined for the light theme, which left near-white text
    # on a near-white pill in dark mode.
    page = theme_page(tmp_path, [make_paper()])
    flag_rule = page[page.index(".flag {"):].split("}")[0]
    assert "var(--bg-chip" in flag_rule and "--tag-bg" not in flag_rule


def test_slug_copes_with_a_missing_theme():
    assert pages.slug(None) == ""


# ---- feed ------------------------------------------------------------------

def feed(tmp_path, *entries):
    import xml.dom.minidom
    pages.generate_feed(list(entries), tmp_path, "https://example.org/")
    return xml.dom.minidom.parse(str(tmp_path / "feed.xml"))


def test_a_control_character_does_not_break_the_feed(tmp_path):
    doc = feed(tmp_path, make_paper(title="Radiance\b Field\x00 Rendering", abstract="Fast\x0c and good."))
    assert doc.getElementsByTagName("title")[1].firstChild.data == "Radiance Field Rendering"
    assert doc.getElementsByTagName("summary")[0].firstChild.data == "Fast and good."


def test_the_feed_survives_an_entry_with_gaps(tmp_path):
    doc = feed(tmp_path, make_paper(title=None, primary_category=None, authors=None))
    assert len(doc.getElementsByTagName("entry")) == 1


def test_feed_times_are_converted_to_utc(tmp_path):
    def updated(value):
        doc = feed(tmp_path, make_paper(added_date=value))
        return doc.getElementsByTagName("entry")[0].getElementsByTagName("updated")[0].firstChild.data

    assert updated("2026-05-01T23:30:00+05:30") == "2026-05-01T18:00:00Z"
    assert updated("2026-05-01T17:46:54") == "2026-05-01T17:46:54Z"      # no offset: stored in UTC
    assert updated("2026-05-01") == "2026-05-01T00:00:00Z"
    assert updated(None) == "2026-01-01T00:00:00Z"
