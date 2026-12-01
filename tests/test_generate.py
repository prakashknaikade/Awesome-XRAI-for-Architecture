"""Build a small site end to end and check what a visitor (or a crawler) gets."""
import json
import subprocess
import sys
from html.parser import HTMLParser

import pytest

from conftest import make_paper
from database import REPO_ROOT, write_paper


# Metadata arrives through pull requests, so a title is untrusted input.
HOSTILE_TITLE = 'BIM & <Digital> Twins: a $5 review </script><img src=x onerror=alert(1)>'


class Outline(HTMLParser):
    """The elements a browser would create, the text it would show, and the
    content of each <script>."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.elements, self.scripts, self.text = [], [], []
        self._script, self._in_title = None, False

    def handle_starttag(self, tag, attrs):
        if self._in_title:
            return   # <title> holds text only, whatever that text looks like
        if tag == "title":
            self._in_title = True
        self.elements.append((tag, dict(attrs)))
        if tag == "script":
            self._script = []

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "script" and self._script is not None and not self._in_title:
            self.scripts.append("".join(self._script))
            self._script = None

    def handle_data(self, data):
        (self._script if self._script is not None else self.text).append(data)


def outline(path):
    parser = Outline()
    parser.feed(path.read_text(encoding="utf-8"))
    return parser


def generate(*args):
    return subprocess.run([sys.executable, "src/generate.py", *args],
                          cwd=REPO_ROOT, capture_output=True, text=True)


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    data = tmp_path_factory.mktemp("papers")
    out = tmp_path_factory.mktemp("site")
    write_paper(make_paper(aliases=["0a1b2c3d", "kerbl2023gaussian"]), data)
    write_paper(make_paper(
        id="smith2024bim", title=HOSTILE_TITLE, year="2024",
        paper="https://example.org/smith", arxiv_id=None, tags=["BIM", "Review Paper"],
        primary_category="Computational BIM and Intelligent Operations",
        bibtex="@article{smith2024bim,\n  title = {BIM},\n  year = {2024}\n}",
    ), data)

    result = generate("--data", str(data), "--out", str(out))
    assert result.returncode == 0, result.stdout + result.stderr
    return out


def test_every_paper_gets_a_card_and_a_page(site):
    index = (site / "index.html").read_text(encoding="utf-8")
    for paper_id in ("kerbl20233d", "smith2024bim"):
        assert f'data-id="{paper_id}"' in index or f"data-id={paper_id}" in index
        assert (site / "papers" / f"{paper_id}.html").exists()


def test_no_template_placeholder_is_left_unfilled(site):
    index = (site / "index.html").read_text(encoding="utf-8")
    assert "${paper_count}" not in index
    assert "2 curated XR and AI research papers" in index


@pytest.mark.parametrize("page", ["papers/smith2024bim.html", "index.html", "analytics.html"])
def test_a_hostile_title_creates_no_elements(site, page):
    doc = outline(site / page)
    assert [tag for tag, _ in doc.elements if tag == "digital"] == []
    # Had the '</script>' in the title closed a script early, the <img> after
    # it would have become a real element carrying the handler.
    assert [attrs for _, attrs in doc.elements if "onerror" in attrs] == []


def test_json_ld_survives_a_hostile_title(site):
    doc = outline(site / "papers" / "smith2024bim.html")
    [json_ld] = [s for s in doc.scripts if '"ScholarlyArticle"' in s]
    assert json.loads(json_ld)["headline"] == HOSTILE_TITLE
    assert "<" not in json_ld


def test_the_title_is_shown_as_written(site):
    doc = outline(site / "papers" / "smith2024bim.html")
    assert HOSTILE_TITLE in "".join(doc.text)


def test_a_former_id_redirects_to_the_current_page(site):
    for alias in ("0a1b2c3d", "kerbl2023gaussian"):
        stub = (site / "papers" / f"{alias}.html").read_text(encoding="utf-8")
        assert 'http-equiv="refresh" content="0; url=kerbl20233d.html"' in stub
        assert 'rel="canonical" href="https://prakashknaikade.github.io/Awesome-XRAI-for-Architecture/papers/kerbl20233d.html"' in stub
        assert 'content="noindex"' in stub


def test_the_index_can_resolve_former_ids(site):
    index = (site / "index.html").read_text(encoding="utf-8")
    assert '"0a1b2c3d":"kerbl20233d"' in index


def test_the_sitemap_lists_papers_but_not_redirects(site):
    sitemap = (site / "sitemap.xml").read_text(encoding="utf-8")
    assert "papers/kerbl20233d.html" in sitemap and "papers/smith2024bim.html" in sitemap
    assert "0a1b2c3d" not in sitemap and "kerbl2023gaussian" not in sitemap


def test_machine_readable_exports(site):
    papers = json.loads((site / "papers.json").read_text(encoding="utf-8"))
    assert sorted(p["id"] for p in papers) == ["kerbl20233d", "smith2024bim"]
    assert all("bibtex" in p and "abstract" in p for p in papers)
    assert "project_page" not in papers[0]   # empty optionals are not exported

    stats = json.loads((site / "stats.json").read_text(encoding="utf-8"))
    assert stats["papers"] == 2
    assert stats["by_category"]["Reality Capture and Digital Twins"] == 1
    assert len(stats["by_category"]) == 6
    assert len(stats["by_subtheme"]) == 15 and stats["by_subtheme"]["Geometric 3D Reconstruction"] == 2
    assert stats["by_type"]["research"] == 2


def test_paper_page_shows_subthemes_and_type(site):
    page = (site / "papers" / "kerbl20233d.html").read_text(encoding="utf-8")
    assert "Geometric 3D Reconstruction" in page and "3.1" in page
    assert "Type: research" in page

    bibtex = json.loads((site / "assets" / "bibtex.json").read_text(encoding="utf-8"))
    assert set(bibtex) == {"kerbl20233d", "smith2024bim"}

    assert json.loads((site / "schema" / "paper.schema.json").read_text(encoding="utf-8"))["title"]
    assert len(json.loads((site / "taxonomy.json").read_text(encoding="utf-8"))["subthemes"]) == 15
    assert (site / "xrai4aec.bib").read_text(encoding="utf-8").count("@") == 2
    llms = (site / "llms.txt").read_text(encoding="utf-8")
    assert llms.startswith("# XRAI4AEC") and "2 research papers" in llms and "papers.json" in llms


def test_a_rebuild_drops_pages_of_papers_that_are_gone(tmp_path):
    data, out = tmp_path / "papers", tmp_path / "site"
    data.mkdir()
    write_paper(make_paper(), data)
    write_paper(make_paper(id="gone2020x", title="Gone", paper="https://example.org/gone", arxiv_id=None,
                           bibtex="@misc{gone2020x, title={x}}"), data)
    assert generate("--data", str(data), "--out", str(out)).returncode == 0
    assert (out / "papers" / "gone2020x.html").exists()

    (data / "gone2020x.yaml").unlink()
    assert generate("--data", str(data), "--out", str(out)).returncode == 0
    assert not (out / "papers" / "gone2020x.html").exists()
    assert (out / "papers" / "kerbl20233d.html").exists()


def test_it_refuses_to_build_into_the_repository_root():
    result = generate("--out", str(REPO_ROOT))
    assert result.returncode == 1
    assert "refusing to build into the repository root" in result.stdout
    assert not (REPO_ROOT / "index.html").exists()


def test_a_broken_paper_file_stops_the_build_with_its_name(tmp_path):
    data = tmp_path / "papers"
    data.mkdir()
    (data / "broken2020x.yaml").write_text("id: [unclosed", encoding="utf-8")
    result = generate("--data", str(data), "--out", str(tmp_path / "site"))
    assert result.returncode == 1
    assert "broken2020x.yaml" in result.stdout


def test_theme_pages_list_papers_by_subtheme(site):
    page = (site / "themes" / "reality-capture-and-digital-twins.html").read_text(encoding="utf-8")
    assert "Geometric 3D Reconstruction" in page and "papers/kerbl20233d.html" in page
    assert "High leverage" in page
    index = (site / "themes" / "index.html").read_text(encoding="utf-8")
    assert index.count('class="theme-card"') == 6


def test_hostile_title_is_escaped_on_the_new_pages(site):
    for page in ("themes/computational-bim-and-intelligent-operations.html", "since-survey.html"):
        doc = outline(site / page)
        assert [attrs for _, attrs in doc.elements if "onerror" in attrs] == [], page


def test_since_survey_and_feed(site):
    since = (site / "since-survey.html").read_text(encoding="utf-8")
    assert "smith2024bim" in since            # not marked in_survey
    import xml.dom.minidom
    feed = xml.dom.minidom.parse(str(site / "feed.xml"))
    assert len(feed.getElementsByTagName("entry")) == 2


def test_index_carries_filters_and_loads_abstracts_lazily(site):
    index = (site / "index.html").read_text(encoding="utf-8")
    assert "All Sub-themes" in index and "All Types" in index
    assert "Radiance field methods have recently revolutionized" not in index   # not inlined any more
    abstracts = json.loads((site / "assets" / "abstracts.json").read_text(encoding="utf-8"))
    assert abstracts["kerbl20233d"].startswith("Radiance field methods")


def test_the_heatmap_is_styled_on_the_page_that_shows_it(site):
    analytics = (site / "analytics.html").read_text(encoding="utf-8")
    assert 'class="heatmap"' in analytics or "class=heatmap" in analytics   # the build minifies
    assert ".heatmap th.row" in analytics.split("</style>")[0]


def test_a_paper_page_has_no_buttons_that_need_the_index_scripts(site):
    # BibTeX and Share are wired up by the index bundle, which paper pages do
    # not load; there they would be buttons that do nothing.
    page = (site / "papers" / "kerbl20233d.html").read_text(encoding="utf-8")
    assert "bibtex-btn" not in page and "share-paper-btn" not in page
    assert "bibtex-block" in page                       # the page's own citation block
    index = (site / "index.html").read_text(encoding="utf-8")
    assert "bibtex-btn" in index and "share-paper-btn" in index


def test_the_build_reports_the_number_of_urls_in_the_sitemap(tmp_path):
    data, out = tmp_path / "papers", tmp_path / "site"
    data.mkdir()
    write_paper(make_paper(), data)
    result = generate("--data", str(data), "--out", str(out))
    assert result.returncode == 0, result.stdout + result.stderr
    urls = (out / "sitemap.xml").read_text(encoding="utf-8").count("<loc>")
    assert urls == 11                                   # 4 fixed pages, 6 themes, 1 paper
    assert f"sitemap.xml ({urls} URLs)" in result.stdout


@pytest.mark.parametrize("theme_line", ["primary_category:\n", ""], ids=["empty", "absent"])
def test_an_entry_without_a_theme_still_builds(tmp_path, theme_line):
    # The generator can be run on data that was never validated.
    data, out = tmp_path / "papers", tmp_path / "site"
    data.mkdir()
    write_paper(make_paper(), data)
    path = data / "kerbl20233d.yaml"
    text = path.read_text(encoding="utf-8")
    assert "primary_category: Reality Capture and Digital Twins\n" in text
    path.write_text(text.replace("primary_category: Reality Capture and Digital Twins\n", theme_line),
                    encoding="utf-8")

    result = generate("--data", str(data), "--out", str(out))
    assert result.returncode == 0, result.stdout + result.stderr
    page = (out / "papers" / "kerbl20233d.html").read_text(encoding="utf-8")
    assert "themes/.html" not in page
    assert "../themes/index.html" in page and "Uncategorized" in page


def test_minifying_keeps_the_dropdown_chevron_intact(site):
    # The CSS minifier removes whitespace inside data URIs, so the SVG in one
    # must not rely on literal spaces to separate its attributes.
    index = (site / "index.html").read_text(encoding="utf-8")
    assert "data:image/svg+xml" in index
    assert "%3Csvgxmlns" not in index and "%3Csvg%20xmlns" in index
