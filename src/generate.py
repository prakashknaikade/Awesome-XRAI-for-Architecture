import yaml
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
from taxonomy import MASTER_TAG_ORDER
from minifier import minify_css, minify_js, minify_html

# helper.HIGHLIGHTED_TAGS is the single source of truth; it is injected into the
# page as window.HIGHLIGHTED_TAGS, so the client never keeps its own copy.
HIGHLIGHTED_CATEGORIES = HIGHLIGHTED_TAGS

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
    return json.dumps(main_schema, ensure_ascii=False, separators=(',', ':'))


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
    return json.dumps(schema, ensure_ascii=False, separators=(',', ':'))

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
        'tag_filters': '',  # initial tag filters populated client-side
        'paper_cards': generate_paper_cards(entries),
        'highlighted_tags_json': json.dumps(sorted(HIGHLIGHTED_CATEGORIES)),
        'master_tag_order_json': json.dumps(MASTER_TAG_ORDER),
        'category_tags_json': json.dumps(category_tags_map),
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
        "analytics_data_json": json.dumps(analytics_rows, ensure_ascii=False),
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
        clean.setdefault('primary_category', 'Uncategorized')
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
            'primary_category': entry.get('primary_category', 'Uncategorized'),
            'authors': generator._authors_str(paper),
            'date_display': date_display,
            'thumbnail': thumbnail,
            'thumb_width': str(thumb_w),
            'thumb_height': str(thumb_h),
            'links_html': generator._generate_links(paper),
            'abstract': abstract or 'No abstract available.',
            'tags_html': tags_html,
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
            raw_keys={'links_html', 'tags_html', 'icon_sprite', 'styles', 'json_ld'},
        )
        (out_dir / f"{pid}.html").write_text(minify_html(html), encoding='utf-8')
        written += 1

    return written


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


def generate_sitemap(output_file: str, entries: List[Dict[str, Any]] | None = None) -> None:
    """Generate sitemap.xml covering the index, analytics and every paper page."""
    today = date.today().isoformat()
    urls = [
        (SITE_URL, today, "weekly", "1.0"),
        (SITE_URL + "analytics.html", today, "monthly", "0.8"),
    ]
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

STATIC_ASSETS = ["assets", "readme_assets", "robots.txt", ".nojekyll", "CNAME"]


def copy_static_assets(repo_root: Path, out_dir: Path) -> None:
    """Copy the runtime assets a deployed build needs into the output directory.

    Only these paths ship. The Pages artifact used to be the whole repository --
    the 420 KB README, the source YAML, main.bib and all of src/ including the
    desktop editor -- none of which the site serves.
    """
    import shutil

    if out_dir.resolve() == repo_root.resolve():
        return  # in-place build; assets are already where they belong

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
    if len(sys.argv) != 3:
        print("Usage: python generate.py <input_yaml> <output_html>")
        print("  e.g. python src/generate.py awesome_xrai_architecture_papers.yaml _site/index.html")
        sys.exit(1)

    try:
        input_yaml = Path(sys.argv[1])
        output_html = Path(sys.argv[2])
        output_html.parent.mkdir(parents=True, exist_ok=True)

        with input_yaml.open('r', encoding='utf-8') as f:
            entries = yaml.safe_load(f) or []

        entries = sort_entries(entries)

        # Bring assets across first: thumbnail dimensions are read from disk
        # relative to the output directory.
        copy_static_assets(Path(__file__).resolve().parent.parent, output_html.parent)

        # index page
        shared = generate_html(entries, str(output_html))
        print(f"Successfully generated {output_html}")

        # shared stylesheet for the paper pages
        css_out = output_html.parent / "assets" / "site.css"
        css_out.parent.mkdir(parents=True, exist_ok=True)
        css_out.write_text(shared['styles'], encoding='utf-8')
        print(f"Generated: {css_out}")

        # per-paper pages (one indexable URL per paper)
        papers_dir = output_html.parent / "papers"
        count = generate_paper_pages(entries, papers_dir, shared['styles'], shared['sprite'])
        print(f"Generated: {count} pages in {papers_dir}/")

        # analytics page (same folder as index output)
        analytics_out = output_html.parent / "analytics.html"
        generate_analytics_html(entries, str(analytics_out))
        print(f"Generated: {analytics_out}")

        # 404 page
        notfound_out = output_html.parent / "404.html"
        generate_404(str(notfound_out), shared['styles'], shared['sprite'])
        print(f"Generated: {notfound_out}")

        # Editor's offline fallback copy. Regenerated here so it cannot drift
        # from the database the way it had (256 papers vs 266).
        editor_data = Path(__file__).resolve().parent / "papers_data.json"
        with open(editor_data, 'w', encoding='utf-8') as f:
            json.dump(entries, f, ensure_ascii=False, default=str)
        print(f"Generated: {editor_data.relative_to(Path.cwd()) if editor_data.is_relative_to(Path.cwd()) else editor_data}")

        # BibTeX side-car, fetched lazily by the page
        bibtex_out = output_html.parent / "assets" / "bibtex.json"
        generate_bibtex_json(entries, str(bibtex_out))
        print(f"Generated: {bibtex_out}")

        # sitemap xml (index + analytics + every paper page)
        sitemap_out = output_html.parent / "sitemap.xml"
        generate_sitemap(str(sitemap_out), entries)
        print(f"Generated: {sitemap_out} ({len(entries) + 2} URLs)")

    except Exception as e:
        print(f"Error: {str(e)}")
        sys.exit(1)

if __name__ == "__main__":
    main()