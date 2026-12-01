import argparse
import html as html_lib
import sys
from pathlib import Path
from typing import List, Dict, Any
from helper import (HIGHLIGHTED_TAGS, generate_year_options, generate_tag_filters,
                    generate_paper_cards, generate_category_options, compute_category_tags)
from utils import read_files, write_output
from template_engine import TemplateEngine
from datetime import datetime, date
import json
import re

sys.path.insert(0, str(Path(__file__).parent / 'static'))
from icons import build_sprite, icon_names
from taxonomy import MASTER_TAG_ORDER, PAPER_TYPES, PRIMARY_CATEGORIES, SUBTHEMES
from minifier import minify_css, minify_js, minify_html
from database import DATA_DIR, REPO_ROOT, DatabaseError, canonical, load_papers
import pages

# helper.HIGHLIGHTED_TAGS is the single source of truth; it is injected into the
# page as window.HIGHLIGHTED_TAGS, so the client never keeps its own copy.
HIGHLIGHTED_CATEGORIES = HIGHLIGHTED_TAGS

def script_json(value, **kwargs) -> str:
    """JSON that is safe to place inside a <script> element.

    json.dumps leaves '<' alone, so a title containing '</script>' would end
    the element and the rest of the title would be parsed as markup. Paper
    metadata arrives through pull requests, which makes that an injection
    route rather than a curiosity. The escapes below are plain JSON, so the
    parsed value is unchanged.
    """
    text = json.dumps(value, ensure_ascii=False, **kwargs)
    for char, escaped in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"),
                          ("\u2028", "\\u2028"), ("\u2029", "\\u2029")):
        text = text.replace(char, escaped)
    return text


def _parse_date(entry: Dict[str, Any]) -> date:
    for key in ("publication_date", "pub_date", "date"):
        v = entry.get(key)
        if not v:
            continue
        fmts = ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%d-%m-%Y", "%Y-%m", "%Y")
        for f in fmts:
            try:
                return datetime.strptime(v, f).date()
            except Exception:
                continue
    # fallback to year
    y = entry.get("year")
    try:
        return date(int(y), 1, 1)
    except Exception:
        return date(1900, 1, 1)

def _authors_str(entry: Dict[str, Any]) -> str:
    a = entry.get("authors")
    if isinstance(a, list):
        return ", ".join(a)
    return a or ""

def sort_entries(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    # Sorting: date (desc), year (desc implicit in date), authors asc, title asc
    def key(e):
        d = _parse_date(e)
        return (-d.toordinal(), _authors_str(e).lower(), e.get("title","").lower())
    return sorted(entries, key=key)

# Captures the icon name plus any styling classes that follow it, e.g.
# <i class="fas fa-sun theme-icon light-icon"></i>, which must be carried over
# to the <svg> or the theme-toggle and info-card icon rules stop matching.
ICON_TAG_RE = re.compile(
    r'<i\s+class="(?:fa[srb]?|fa-solid|fa-regular|fa-brands)\s+fa-([a-z0-9-]+)'
    r'((?:\s+[A-Za-z0-9_-]+)*)\s*"[^>]*>\s*</i>'
)


def rewrite_icons(text: str, source: str) -> str:
    """Swap Font Awesome <i> tags for references into the inline SVG sprite.

    Applied to the templates and to the JS bundle, since several buttons are
    rebuilt at runtime with innerHTML.
    """
    known = icon_names()
    unknown: set[str] = set()

    def repl(match: re.Match) -> str:
        name, extra_classes = match.group(1), (match.group(2) or '').strip()
        if name not in known:
            unknown.add(name)
            return match.group(0)
        classes = f"icon {extra_classes}".strip()
        return (f'<svg class="{classes}" aria-hidden="true" focusable="false">'
                f'<use href="#icon-{name}"></use></svg>')

    out = ICON_TAG_RE.sub(repl, text)
    if unknown:
        print(f"  WARNING: {source} references icons missing from the sprite: "
              f"{sorted(unknown)}")
    return out


SITE_URL = "https://prakashknaikade.github.io/Awesome-XRAI-for-Architecture/"
SITE_NAME = "XRAI4AEC"
SITE_DESCRIPTION = (
    "A curated collection of papers focused on XR+AI for AEC (XRAI4AEC) and related "
    "technologies such as BIM, (2D/3D) computer vision, computer graphics, LLMs, VLMS, "
    "GenAI, deep/machine learning and data science."
)


def author_list(entry: Dict[str, Any]) -> List[Dict[str, str]]:
    """Normalize the authors field into schema.org Person objects."""
    authors = entry.get("authors", "")
    if isinstance(authors, list):
        names = [str(a).strip() for a in authors]
    else:
        names = [a.strip() for a in str(authors or "").split(",")]
    return [{"@type": "Person", "name": n} for n in names if n]


def date_published(entry: Dict[str, Any]) -> str:
    pub_date = entry.get("publication_date")
    return pub_date[:10] if pub_date else str(entry.get("year", ""))


def paper_page_path(entry: Dict[str, Any]) -> str:
    return f"papers/{entry.get('id', '')}.html"


def generate_json_ld(entries: List[Dict[str, Any]]) -> str:
    """Structured data for the index page.

    An ItemList of links, not 261 embedded ScholarlyArticle objects. The old
    version inlined a 500-character abstract per paper -- 376 KB, a quarter of
    the page -- duplicating text already present in the cards. The full
    per-paper schema now lives on each paper's own page, where it can actually
    earn an indexed result.
    """
    items = [
        {
            "@type": "ListItem",
            "position": i,
            "url": SITE_URL + paper_page_path(entry),
            "name": entry.get("title", ""),
        }
        for i, entry in enumerate(entries, start=1)
    ]

    main_schema = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": "XRAI4AEC: Awesome XR & AI for AEC Research Papers Database",
        "description": SITE_DESCRIPTION,
        "url": SITE_URL,
        "dateModified": date.today().isoformat(),
        "isPartOf": {"@type": "WebSite", "name": SITE_NAME, "url": SITE_URL},
        "mainEntity": {
            "@type": "ItemList",
            "name": "XRAI4AEC papers",
            "numberOfItems": len(items),
            "itemListElement": items,
        },
    }
    return script_json(main_schema, separators=(',', ':'))


def generate_paper_json_ld(entry: Dict[str, Any]) -> str:
    """Full ScholarlyArticle schema for a single paper page."""
    schema = {
        "@context": "https://schema.org",
        "@type": "ScholarlyArticle",
        "headline": entry.get("title", ""),
        "name": entry.get("title", ""),
        "author": author_list(entry),
        "datePublished": date_published(entry),
        "abstract": entry.get("abstract", "") or "",
        "keywords": ", ".join(entry.get("tags", [])),
        "url": SITE_URL + paper_page_path(entry),
        "isPartOf": {
            "@type": "CollectionPage",
            "name": "XRAI4AEC",
            "url": SITE_URL,
        },
    }
    source = entry.get("paper") or ""
    if source:
        schema["sameAs"] = source
    if entry.get("thumbnail"):
        schema["image"] = SITE_URL + entry["thumbnail"]
    return script_json(schema, separators=(',', ':'))

def generate_html(entries: List[Dict[str, Any]], output_file: str) -> None:
    """Generate optimized HTML page while preserving design."""
    base_dir = Path(__file__).parent

    # SORT entries before any downstream generation
    # entries = sort_entries(entries)

    # theme.css last: it carries the themed overrides that must win.
    css_files = [
        'static/css/base.css',
        'static/css/components.css',
        'static/css/responsive.css',
        'static/css/theme.css',
    ]
    js_files = [
        'static/js/state.js',
        'static/js/utils.js',
        'static/js/filters.js',
        'static/js/selection.js',
        'static/js/sharing.js',
        'static/js/bibtex.js',
        'static/js/dropdown.js',
        'static/js/navigation.js',
        'static/js/theme.js',
        'static/js/main.js'
    ]
    
    css_content = read_files(base_dir, css_files)
    js_content = read_files(base_dir, js_files)

    template = TemplateEngine(base_dir / 'templates/index.html')

    category_tags_map = compute_category_tags(entries)

    context = {
        'styles': minify_css('\n'.join(css_content)),
        'scripts': minify_js(rewrite_icons('\n'.join(js_content), 'js bundle')),
        'icon_sprite': build_sprite(),
        'year_options': generate_year_options(entries),
        # ensure category_options NOT duplicating All Categories (template holds the all option)
        'category_options': generate_category_options(entries),
        'subtheme_options': "\n".join(
            f'<option value="{html_lib.escape(st["name"], quote=True)}">{st["section"]} {html_lib.escape(st["name"])}</option>'
            for st in SUBTHEMES),
        'type_options': "\n".join(f'<option value="{t}">{t}</option>' for t in PAPER_TYPES),
        'tag_filters': '',  # initial tag filters populated client-side
        'paper_cards': generate_paper_cards(entries),
        'highlighted_tags_json': script_json(sorted(HIGHLIGHTED_CATEGORIES)),
        'master_tag_order_json': script_json(MASTER_TAG_ORDER),
        'category_tags_json': script_json(category_tags_map),
        'id_aliases_json': script_json(alias_map(entries), separators=(',', ':')),
        'paper_count': str(len(entries)),
        'json_ld_schema': generate_json_ld(entries),
    }

    html = minify_html(rewrite_icons(template.render(context), 'templates/index.html'))
    write_output(output_file, html)

    # Handed to generate_paper_pages so the paper pages reuse the same minified
    # stylesheet and sprite instead of rebuilding them 261 times.
    return {'styles': context['styles'], 'sprite': context['icon_sprite']}

def _safe_int(v):
    try:
        return int(str(v).strip())
    except Exception:
        return None

def _safe_list(v):
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    return []

def _analytics_record(paper: dict) -> dict:
    return {
        "id": str(paper.get("id", "")).strip(),
        "title": str(paper.get("title", "")).strip(),
        "year": _safe_int(paper.get("year")),
        "primary_category": str(paper.get("primary_category", "Uncategorized")).strip() or "Uncategorized",
        "tags": _safe_list(paper.get("tags")),
        "authors": str(paper.get("authors", "")).strip(),
    }

def generate_analytics_html(entries: list[dict], output_file: str) -> None:
    base_dir = Path(__file__).resolve().parent
    template = TemplateEngine(base_dir / "templates" / "analytics.html")

    analytics_rows = [_analytics_record(e) for e in entries]

    context = {
        # embedded JS literal; no extra data file needed
        "analytics_data_json": script_json(analytics_rows),
        "subtheme_heatmap": pages.subtheme_heatmap(entries),
    }

    html = minify_html(rewrite_icons(template.render(context), 'templates/analytics.html'))
    write_output(output_file, html)

def generate_paper_pages(entries: List[Dict[str, Any]], out_dir: Path,
                         styles: str, sprite: str) -> int:
    """Write papers/<id>.html for every entry.

    The index is a single URL for 261 papers, so nothing was individually
    indexable. Each page carries full ScholarlyArticle JSON-LD, a canonical
    link, its own OG tags, the abstract as real body text and an inline BibTeX
    block.
    """
    from paper_generator import PaperCardGenerator, esc
    from paper_schema import Paper
    from dataclasses import fields as dataclass_fields

    base_dir = Path(__file__).parent
    paper_template = (base_dir / 'templates/paper.html').read_text(encoding='utf-8')
    generator = PaperCardGenerator(base_dir / 'templates')
    allowed = {f.name for f in dataclass_fields(Paper)}

    out_dir.mkdir(parents=True, exist_ok=True)
    written = 0

    for entry in entries:
        pid = str(entry.get('id') or '').strip()
        if not pid:
            continue

        clean = {k: v for k, v in entry.items() if k in allowed}
        # `or`, not a default: an empty `primary_category:` in the YAML is None.
        category = entry.get('primary_category') or 'Uncategorized'
        clean['primary_category'] = category
        if isinstance(clean.get('authors'), str):
            clean['authors'] = [a.strip() for a in clean['authors'].split(',') if a.strip()]
        paper = Paper(**clean)

        thumbnail = generator._resolve_thumbnail(paper)
        thumb_w, thumb_h = generator._thumbnail_dimensions(thumbnail)

        abstract = str(entry.get('abstract') or '').strip()
        # og:description and meta description want a single trimmed sentence-ish blurb
        summary = ' '.join(abstract.split())
        if len(summary) > 155:
            summary = summary[:152].rsplit(' ', 1)[0] + '...'
        if not summary:
            summary = f"{entry.get('title', '')} - XRAI4AEC paper database."

        tags_html = ''.join(
            f'<span class="paper-tag">{esc(t)}</span>' for t in (entry.get('tags') or [])
        )
        section_of = {st['name']: st['section'] for st in SUBTHEMES}
        theme_of = {st['name']: st['theme'] for st in SUBTHEMES}
        subthemes_html = ''.join(
            f'<li><a href="../themes/{pages.slug(theme_of.get(name, ""))}.html#s{esc(section_of.get(name, "").replace(".", "-"))}">'
            f'&sect;{esc(section_of.get(name, ""))} {esc(name)}</a></li>'
            for name in (entry.get('subthemes') or [])
        )

        pub = entry.get('publication_date')
        date_display = f"Published {pub[:10]}" if pub else f"Published {entry.get('year', '')}"

        og_image = (SITE_URL + thumbnail) if not thumbnail.endswith('placeholder.svg') \
            else SITE_URL + 'readme_assets/XRAI4AEC_naming_context.png'

        context = {
            'title_escaped': entry.get('title', ''),
            'meta_description': summary,
            'canonical_url': SITE_URL + paper_page_path(entry),
            'og_image': og_image,
            'json_ld': generate_paper_json_ld(entry),
            'styles': styles,
            'icon_sprite': sprite,
            'primary_category': category,
            'authors': generator._authors_str(paper),
            'date_display': date_display,
            'thumbnail': thumbnail,
            'thumb_width': str(thumb_w),
            'thumb_height': str(thumb_h),
            'links_html': generator._generate_links(paper, card=False),
            'abstract': abstract or 'No abstract available.',
            'tags_html': tags_html,
            'subthemes_html': subthemes_html,
            'paper_type': str(entry.get('type') or 'research'),
            'related_html': pages.related_html(entry, entries),
            'correction_html': pages.correction_html(entry),
            # Only the six themes have a page; anything else gets the overview.
            'theme_url': (pages.theme_url(category) if category in PRIMARY_CATEGORIES
                          else 'themes/index.html'),
            'survey_note': (' · cited in the survey (v1, May 2026)' if entry.get('in_survey') else ''),
            'bibtex': str(entry.get('bibtex') or '').strip(),
            'paper_count': str(len(entries)),
        }

        # Reuse the card generator's single-pass, escaping substitution so a '$'
        # or a quote in a title cannot corrupt the page. Only these five values
        # are already-safe markup; everything else (title, abstract, bibtex...)
        # gets escaped.
        html = generator._replace_placeholders(
            paper_template,
            context,
            raw_keys={'links_html', 'tags_html', 'subthemes_html', 'related_html', 'correction_html',
                      'icon_sprite', 'styles', 'json_ld'},
        )
        (out_dir / f"{pid}.html").write_text(minify_html(html), encoding='utf-8')
        written += 1

    return written


def alias_map(entries: List[Dict[str, Any]]) -> Dict[str, str]:
    """Former id -> current id, for every paper that has been renamed."""
    return {
        alias: str(entry["id"])
        for entry in entries
        for alias in (entry.get("aliases") or [])
    }


def generate_redirects(entries: List[Dict[str, Any]], out_dir: Path) -> int:
    """Write papers/<former id>.html pointing at the paper's current page.

    Ids are page URLs, so renaming one would otherwise break every link and
    search result that points at the old address. A static host cannot issue a
    301, so each former id gets a stub that redirects immediately and names the
    new address as canonical. The stubs are kept out of the sitemap.
    """
    written = 0
    for alias, current in alias_map(entries).items():
        target = f"{current}.html"
        canonical_url = SITE_URL + f"papers/{target}"
        (out_dir / f"{alias}.html").write_text(
            '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="UTF-8">\n'
            '<title>This page has moved | XRAI4AEC</title>\n'
            '<meta name="robots" content="noindex">\n'
            f'<link rel="canonical" href="{html_lib.escape(canonical_url, quote=True)}">\n'
            f'<meta http-equiv="refresh" content="0; url={html_lib.escape(target, quote=True)}">\n'
            '</head>\n<body>\n'
            f'<p>This paper\'s page has moved to <a href="{html_lib.escape(target, quote=True)}">'
            f'{html_lib.escape(canonical_url)}</a>.</p>\n'
            '</body>\n</html>\n',
            encoding='utf-8',
        )
        written += 1
    return written


def generate_data_exports(entries: List[Dict[str, Any]], out_dir: Path) -> None:
    """Machine-readable copies of the database, published next to the site.

    papers.json is the whole database as one array, for scripts, agents and the
    editor's read-only fallback. stats.json is a few counts, small enough for a
    README badge to query.
    """
    records = [canonical(e) for e in entries]
    with open(out_dir / "papers.json", 'w', encoding='utf-8') as f:
        json.dump(records, f, ensure_ascii=False, separators=(',', ':'), default=str)

    by_category = {c: 0 for c in PRIMARY_CATEGORIES}
    for e in entries:
        category = e.get("primary_category") or "Uncategorized"
        by_category[category] = by_category.get(category, 0) + 1
    by_subtheme = {st["name"]: 0 for st in SUBTHEMES}
    by_type = {t: 0 for t in PAPER_TYPES}
    for e in entries:
        for name in e.get("subthemes") or []:
            by_subtheme[name] = by_subtheme.get(name, 0) + 1
        by_type[e.get("type") or "research"] = by_type.get(e.get("type") or "research", 0) + 1
    stats = {
        "papers": len(entries),
        "in_survey_v1": sum(1 for e in entries if e.get("in_survey")),
        "by_category": by_category,
        "by_subtheme": by_subtheme,
        "by_type": by_type,
        "generated": date.today().isoformat(),
    }
    with open(out_dir / "stats.json", 'w', encoding='utf-8') as f:
        json.dump(stats, f, ensure_ascii=False, indent=1)

    from query import taxonomy
    with open(out_dir / "taxonomy.json", 'w', encoding='utf-8') as f:
        json.dump(taxonomy(), f, ensure_ascii=False, indent=1)

    bib = "\n\n".join(str(e.get("bibtex") or "").strip() for e in entries if e.get("bibtex"))
    (out_dir / "xrai4aec.bib").write_text(bib + "\n", encoding="utf-8")

    (out_dir / "llms.txt").write_text(llms_txt(entries, stats), encoding="utf-8")


def llms_txt(entries: List[Dict[str, Any]], stats: Dict[str, Any]) -> str:
    """The site described for language models (https://llmstxt.org)."""
    repo = "https://github.com/prakashknaikade/Awesome-XRAI-for-Architecture"
    themes = "\n".join(f"- {name}: {count} papers" for name, count in stats["by_category"].items())
    subthemes = "\n".join(
        f"- {st['section']} {st['name']} ({st['theme']}): {stats['by_subtheme'].get(st['name'], 0)} papers"
        for st in SUBTHEMES
    )
    return f"""# XRAI4AEC

> A curated, living database of {len(entries)} research papers on extended reality (XR) and artificial
> intelligence (AI) for architecture, engineering and construction (AEC), organised by the six themes
> and fifteen sub-themes of the survey "XRAI for Intelligent and Sustainable AEC" (Naikade et al.,
> 2026, https://doi.org/10.5281/zenodo.20283895). {stats['in_survey_v1']} of the papers are cited in
> v1 of the survey; the rest were added since.

Each paper has a theme, one or more sub-themes, a type ({', '.join(PAPER_TYPES)}), fine-grained tags,
an abstract, links and a BibTeX entry. Paper ids are first-author surname + year + first title word.

## Data

- [papers.json]({SITE_URL}papers.json): every paper, full records, one JSON array
- [taxonomy.json]({SITE_URL}taxonomy.json): allowed themes, sub-themes (with survey sections and flags), types and tags
- [stats.json]({SITE_URL}stats.json): counts per theme, sub-theme and type
- [xrai4aec.bib]({SITE_URL}xrai4aec.bib): all citations, keyed by paper id
- [paper.schema.json]({SITE_URL}schema/paper.schema.json): JSON Schema of one entry
- Paper pages: {SITE_URL}papers/<id>.html
- [Theme pages]({SITE_URL}themes/index.html): papers by theme and sub-theme, with the survey's flags
- [Since the survey]({SITE_URL}since-survey.html) and the [Atom feed]({SITE_URL}feed.xml) of additions

## Themes

{themes}

## Sub-themes

{subthemes}

## Contributing (including with an AI agent)

- [AGENTS.md]({repo}/blob/main/AGENTS.md): how to work in the repository
- [SCOPE.md]({repo}/blob/main/SCOPE.md): what belongs in the database
- [CONTRIBUTING.md]({repo}/blob/main/CONTRIBUTING.md): fields, citations, review
- The repository ships an MCP server (src/mcp_server.py) and a CLI (xrai.py) for search, duplicate
  checks and validating a proposed entry.
"""


def generate_404(output_file: str, styles: str, sprite: str) -> None:
    """GitHub Pages serves 404.html for unknown paths; without one it shows its
    own generic page with no route back to the site."""
    html = f"""<!DOCTYPE HTML>
<html lang="en">
<head>
<script>(function(){{document.documentElement.setAttribute('data-theme',localStorage.getItem('theme')||'auto');}})();</script>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Page not found | XRAI4AEC</title>
<meta name="robots" content="noindex">
<link rel="icon" href="/Awesome-XRAI-for-Architecture/assets/favicon.svg" type="image/svg+xml">
<style>{styles}</style>
</head>
<body class="paper-page">
{sprite}
<div class="container">
<main class="paper-page-main">
<h1>Page not found</h1>
<p>That page does not exist. It may have been renamed, or the link may be incomplete.</p>
<p><a href="{SITE_URL}">Browse all XRAI4AEC papers &rarr;</a></p>
</main>
</div>
</body>
</html>
"""
    Path(output_file).write_text(minify_html(html), encoding='utf-8')


def generate_bibtex_json(entries: List[Dict[str, Any]], output_file: str) -> None:
    """Write id -> BibTeX as a separate file.

    Kept out of the HTML on purpose: 261 entries is ~150 KB that only matters to
    the fraction of visitors who actually want a citation, so the page fetches it
    once on the first BibTeX click instead of shipping it to everyone.
    """
    mapping = {
        str(e.get("id", "")): str(e.get("bibtex", "")).strip()
        for e in entries
        if e.get("id") and str(e.get("bibtex") or "").strip()
    }
    Path(output_file).parent.mkdir(parents=True, exist_ok=True)
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(mapping, f, ensure_ascii=False, separators=(',', ':'))


def _sitemap_lastmod(entry: Dict[str, Any], fallback: str) -> str:
    """Per-paper lastmod, preferring when the entry was added to the list."""
    for key in ("added_date", "publication_date"):
        value = str(entry.get(key) or "")[:10]
        if len(value) == 10:
            return value
    return fallback


def generate_sitemap(output_file: str, entries: List[Dict[str, Any]] | None = None) -> int:
    """Generate sitemap.xml covering the index, analytics, theme pages and
    every paper page. Returns the number of URLs written."""
    today = date.today().isoformat()
    urls = [
        (SITE_URL, today, "weekly", "1.0"),
        (SITE_URL + "analytics.html", today, "monthly", "0.8"),
        (SITE_URL + "since-survey.html", today, "weekly", "0.7"),
        (SITE_URL + "themes/index.html", today, "monthly", "0.8"),
    ] + [(SITE_URL + pages.theme_url(t), today, "weekly", "0.8") for t in PRIMARY_CATEGORIES]
    for entry in entries or []:
        if entry.get("id"):
            urls.append((SITE_URL + paper_page_path(entry),
                         _sitemap_lastmod(entry, today), "yearly", "0.6"))

    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, lastmod, changefreq, priority in urls:
        lines.append("  <url>")
        lines.append(f"    <loc>{loc}</loc>")
        lines.append(f"    <lastmod>{lastmod}</lastmod>")
        lines.append(f"    <changefreq>{changefreq}</changefreq>")
        lines.append(f"    <priority>{priority}</priority>")
        lines.append("  </url>")
    lines.append("</urlset>")

    with open(output_file, 'w', encoding='utf-8') as f:
        f.write("\n".join(lines) + "\n")
    return len(urls)

STATIC_ASSETS = ["assets", "readme_assets", "schema", "robots.txt", ".nojekyll", "CNAME"]


def copy_static_assets(repo_root: Path, out_dir: Path) -> None:
    """Copy the runtime assets a deployed build needs into the output directory.

    Only these paths ship. The Pages artifact used to be the whole repository --
    the 420 KB README, the source YAML, main.bib and all of src/ including the
    desktop editor -- none of which the site serves.
    """
    import shutil

    def skip_superseded(directory, names):
        """Don't ship a JPEG/PNG that a WebP sibling has replaced.

        The originals stay in the repo as the source for optimize_images.py,
        but the pages only ever reference the .webp.
        """
        here = Path(directory)
        return {
            name for name in names
            if Path(name).suffix.lower() in ('.jpg', '.jpeg', '.png')
            and (here / name).with_suffix('.webp').exists()
        }

    for name in STATIC_ASSETS:
        src = repo_root / name
        if not src.exists():
            continue
        dst = out_dir / name
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True, ignore=skip_superseded)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def main():
    ap = argparse.ArgumentParser(description="Generate the XRAI4AEC site.")
    ap.add_argument("--data", default=str(DATA_DIR),
                    help="directory holding one YAML file per paper (default: data/papers)")
    ap.add_argument("--out", default=str(REPO_ROOT / "_site"),
                    help="output directory (default: _site)")
    args = ap.parse_args()

    out_dir = Path(args.out).resolve()
    if out_dir == REPO_ROOT:
        # The generated site used to be committed at the repository root, which
        # made every contribution conflict with every other. It is build output
        # now, and only ever lives in its own directory.
        print("Error: refusing to build into the repository root; use --out _site")
        sys.exit(1)

    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        output_html = out_dir / "index.html"

        entries = sort_entries(load_papers(args.data))

        # Bring assets across first: thumbnail dimensions are read from disk
        # relative to the output directory.
        copy_static_assets(REPO_ROOT, out_dir)

        # index page
        shared = generate_html(entries, str(output_html))
        print(f"Successfully generated {output_html}")

        # shared stylesheet for the paper pages
        css_out = out_dir / "assets" / "site.css"
        css_out.parent.mkdir(parents=True, exist_ok=True)
        css_out.write_text(shared['styles'], encoding='utf-8')
        print(f"Generated: {css_out}")

        # per-paper pages (one indexable URL per paper). Cleared first so a
        # deleted or renamed paper does not leave its old page behind.
        papers_dir = out_dir / "papers"
        if papers_dir.is_dir():
            for stale in papers_dir.glob("*.html"):
                stale.unlink()
        count = generate_paper_pages(entries, papers_dir, shared['styles'], shared['sprite'])
        redirects = generate_redirects(entries, papers_dir)
        print(f"Generated: {count} pages in {papers_dir}/ (+{redirects} redirects from former ids)")

        # analytics page
        analytics_out = out_dir / "analytics.html"
        generate_analytics_html(entries, str(analytics_out))
        print(f"Generated: {analytics_out}")

        # theme landing pages, "since the survey", feed
        n_theme = pages.generate_theme_pages(entries, out_dir, shared['styles'], shared['sprite'], SITE_URL)
        n_new = pages.generate_since_survey(entries, out_dir, shared['styles'], shared['sprite'], SITE_URL)
        pages.generate_feed(entries, out_dir, SITE_URL)
        print(f"Generated: {n_theme} theme pages, since-survey.html ({n_new} papers), feed.xml")

        # 404 page
        notfound_out = out_dir / "404.html"
        generate_404(str(notfound_out), shared['styles'], shared['sprite'])
        print(f"Generated: {notfound_out}")

        # machine-readable exports
        generate_data_exports(entries, out_dir)
        print(f"Generated: {out_dir / 'papers.json'}, {out_dir / 'stats.json'}")

        # BibTeX side-car, fetched lazily by the page
        # Abstracts for the index, fetched on the first "Show Abstract" or search
        abstracts_out = out_dir / "assets" / "abstracts.json"
        abstracts_out.write_text(json.dumps({str(e["id"]): str(e.get("abstract") or "") for e in entries},
                                            ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

        bibtex_out = out_dir / "assets" / "bibtex.json"
        generate_bibtex_json(entries, str(bibtex_out))
        print(f"Generated: {bibtex_out}")

        # sitemap xml (index, analytics, theme pages, every paper page)
        sitemap_out = out_dir / "sitemap.xml"
        url_count = generate_sitemap(str(sitemap_out), entries)
        print(f"Generated: {sitemap_out} ({url_count} URLs)")

        print(f"Built {len(entries)} papers into {out_dir}/")

    except DatabaseError as e:
        print(f"Error: the database cannot be read:\n{e}")
        sys.exit(1)
    except Exception as e:
        print(f"Error: {str(e)}")
        sys.exit(1)

if __name__ == "__main__":
    main()
