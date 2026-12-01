"""Extra pages of the site: theme landing pages, "since the survey", the Atom
feed, related papers and the sub-theme x year heatmap.

Everything is rendered from the database at build time and escaped here;
paper metadata arrives through pull requests and is treated as untrusted.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import quote

from taxonomy import PRIMARY_CATEGORIES, SUBTHEMES

REPO_URL = "https://github.com/prakashknaikade/Awesome-XRAI-for-Architecture"
FLAG_LABELS = {
    "high-leverage": "High leverage", "urgent-priority": "Urgent priority", "uncertain-impact": "Uncertain impact",
    "hci-hbi-needed": "HCI-HBI studies needed", "hci-hbi-evaluated": "HCI-HBI evaluated",
}


# XML 1.0 allows tab, line feed and carriage return below U+0020 and nothing
# else. One stray control character (they survive PDF text extraction) makes
# the whole feed unparseable for every subscriber.
_XML_ILLEGAL_RE = re.compile(r"[^\x09\x0A\x0D\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]")


def _xml(value, attr: bool = False) -> str:
    """Escape a value for an XML text node or attribute, dropping what XML forbids."""
    return escape(_XML_ILLEGAL_RE.sub("", str(value or "")), quote=attr)


def slug(text) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")


def theme_url(theme: str, prefix: str = "") -> str:
    return f"{prefix}themes/{slug(theme)}.html"


def _year(e) -> int:
    try:
        return int(str(e.get("year")))
    except ValueError:
        return 0


def _page(title: str, body: str, styles: str, sprite: str, site_url: str, canonical: str,
          depth: int = 1, description: str = "") -> str:
    up = "../" * depth
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<script>(function(){{document.documentElement.setAttribute('data-theme',localStorage.getItem('theme')||'auto');}})();</script>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} | XRAI4AEC</title>
<meta name="description" content="{escape(description or title, quote=True)}">
<link rel="canonical" href="{escape(site_url + canonical, quote=True)}">
<link rel="icon" href="{up}assets/favicon.svg" type="image/svg+xml">
<link rel="alternate" type="application/atom+xml" title="XRAI4AEC: new papers" href="{up}feed.xml">
<style>{styles}
.theme-page h2 {{ margin-top: 2rem; }}
.flag {{ display:inline-block; font-size:.75rem; padding:1px 8px; margin:0 4px 4px 0; border-radius:10px;
         background: var(--bg-chip, #eef2f7); color: var(--text-secondary, #555); }}
.paper-list {{ list-style: none; padding: 0; }}
.paper-list li {{ padding: .35rem 0; border-bottom: 1px solid var(--border-color, #e5e5e5); }}
.paper-list .meta {{ color: var(--text-secondary, #666); font-size: .85rem; }}
.theme-grid {{ display:grid; grid-template-columns: repeat(auto-fit, minmax(260px,1fr)); gap: 1rem; }}
.theme-card {{ padding: 1rem; border: 1px solid var(--border-color, #e5e5e5); border-radius: 10px; }}
</style>
</head>
<body class="paper-page">
{sprite}
<div class="container">
<header class="paper-page-header"><nav aria-label="Breadcrumb">
<a class="paper-page-back" href="{up}index.html">All papers</a> &middot;
<a href="{up}themes/index.html">Themes</a> &middot; <a href="{up}since-survey.html">Since the survey</a> &middot;
<a href="{up}analytics.html">Analytics</a></nav></header>
<main class="paper-page-main theme-page">
{body}
</main>
<footer class="paper-page-footer"><p><a href="{REPO_URL}">XRAI4AEC on GitHub</a> &middot;
<a href="{up}feed.xml">Feed of new papers</a></p></footer>
</div>
</body>
</html>
"""


def _paper_li(e, prefix: str, mark_uncited: bool = True) -> str:
    marks = [escape(str(e.get("type") or "research"))]
    # in_survey records whether v1 of the survey cites the paper. It says
    # nothing about when the entry was added, so the label must not either.
    if mark_uncited and not e.get("in_survey"):
        marks.append("not cited in survey v1")
    return (f'<li><a href="{prefix}papers/{escape(e["id"], quote=True)}.html">{escape(str(e.get("title") or ""))}</a> '
            f'<span class="meta">({escape(str(e.get("year") or ""))}; {", ".join(marks)})</span></li>')


def _flags(st) -> str:
    return "".join(f'<span class="flag">{FLAG_LABELS.get(f, f)}</span>' for f in st["flags"])


def generate_theme_pages(entries, out_dir: Path, styles: str, sprite: str, site_url: str) -> int:
    themes_dir = out_dir / "themes"
    themes_dir.mkdir(parents=True, exist_ok=True)
    # Newest year first, then A-Z by title within the year.
    newest = lambda es: sorted(es, key=lambda e: (-_year(e), str(e.get("title") or "").lower()))  # noqa: E731

    cards = []
    for theme in PRIMARY_CATEGORIES:
        mine = [e for e in entries if e.get("primary_category") == theme]
        subs = [st for st in SUBTHEMES if st["theme"] == theme]
        sections = []
        for st in subs:
            members = newest([e for e in entries if st["name"] in (e.get("subthemes") or [])])
            outside = sum(1 for e in members if e.get("primary_category") != theme)
            sections.append(
                f'<h2 id="s{st["section"].replace(".", "-")}">&sect;{st["section"]} {escape(st["name"])} '
                f'<small>({len(members)})</small></h2><p>{_flags(st)}</p>'
                f'<p><a href="../index.html?subtheme={escape(quote(st["name"], safe=""), quote=True)}">Search and filter these papers</a>'
                + (f' &middot; {outside} filed under another theme' if outside else '') + '</p>'
                f'<ul class="paper-list">{"".join(_paper_li(e, "../") for e in members)}</ul>')
        unplaced = newest([e for e in mine if not set(e.get("subthemes") or []) & {s["name"] for s in subs}])
        if unplaced:
            sections.append(f'<h2>Also filed under this theme <small>({len(unplaced)})</small></h2>'
                            f'<p>Primarily about sub-themes of other themes.</p>'
                            f'<ul class="paper-list">{"".join(_paper_li(e, "../") for e in unplaced)}</ul>')
        types = Counter(e.get("type") or "research" for e in mine)
        body = (f'<h1>{escape(theme)}</h1><p>{len(mine)} papers filed under this theme of the '
                f'<a href="https://doi.org/10.5281/zenodo.20283895">XRAI4AEC survey</a> '
                f'({", ".join(f"{n} {escape(str(t))}" for t, n in types.most_common())}). Sub-themes and their '
                f'flags follow the survey; a paper can contribute to several sub-themes.</p>'
                + "".join(sections))
        (themes_dir / f"{slug(theme)}.html").write_text(
            _page(theme, body, styles, sprite, site_url, theme_url(theme),
                  description=f"{len(mine)} papers on {theme}: XR and AI for architecture, engineering and construction."),
            encoding="utf-8")
        sub_links = "".join(f'<li><a href="{slug(theme)}.html#s{s["section"].replace(".", "-")}">&sect;{s["section"]} '
                            f'{escape(s["name"])}</a></li>' for s in subs)
        cards.append(f'<div class="theme-card"><h2><a href="{slug(theme)}.html">{escape(theme)}</a></h2>'
                     f'<p>{len(mine)} papers</p><ul>{sub_links}</ul></div>')

    index = (f'<h1>Themes</h1><p>The {len(entries)} papers follow the six themes and fifteen sub-themes of the '
             f'XRAI4AEC survey.</p><div class="theme-grid">{"".join(cards)}</div>')
    (themes_dir / "index.html").write_text(
        _page("Themes", index, styles, sprite, site_url, "themes/index.html"), encoding="utf-8")
    return len(PRIMARY_CATEGORIES) + 1


def generate_since_survey(entries, out_dir: Path, styles: str, sprite: str, site_url: str) -> int:
    new = [e for e in entries if not e.get("in_survey")]
    new.sort(key=lambda e: str(e.get("added_date") or ""), reverse=True)
    groups = []
    for theme in PRIMARY_CATEGORIES:
        mine = [e for e in new if e.get("primary_category") == theme]
        if mine:
            groups.append(f'<h2><a href="{theme_url(theme)}">{escape(theme)}</a> <small>({len(mine)})</small></h2>'
                          f'<ul class="paper-list">{"".join(_paper_li(e, "", mark_uncited=False) for e in mine)}</ul>')
    body = (f'<h1>Since the survey</h1><p>v1 of the survey (May 2026) cites {len(entries) - len(new)} of these '
            f'papers. The database is a living resource: <strong>{len(new)}</strong> papers are not cited in v1, '
            f'either added since or included alongside it. Newest first. '
            f'<a href="feed.xml">Subscribe to the feed</a> to hear about new additions.</p>' + "".join(groups))
    (out_dir / "since-survey.html").write_text(
        _page("Since the survey", body, styles, sprite, site_url, "since-survey.html", depth=0), encoding="utf-8")
    return len(new)


def generate_feed(entries, out_dir: Path, site_url: str, limit: int = 50) -> None:
    """Atom feed of the most recently added papers."""
    def stamp(value) -> str:
        text = str(value or "").strip()
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            dt = datetime(int(text[:4]) if text[:4].isdigit() else 2026, 1, 1)
        # A value with an offset is converted; one without is read as UTC,
        # which is what new entries are stamped in (see database.now_stamp).
        dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    recent = sorted(entries, key=lambda e: str(e.get("added_date") or ""), reverse=True)[:limit]
    items = []
    for e in recent:
        url = f"{site_url}papers/{e['id']}.html"
        summary = " ".join(str(e.get("abstract") or "").split())[:600]
        items.append(f"""<entry>
<title>{_xml(e.get('title'))}</title>
<link href="{_xml(url, attr=True)}"/>
<id>{_xml(url)}</id>
<updated>{stamp(e.get('added_date'))}</updated>
<author><name>{_xml(str(e.get('authors') or '')[:200])}</name></author>
<category term="{_xml(e.get('primary_category'), attr=True)}"/>
<summary>{_xml(summary)}</summary>
</entry>""")
    updated = stamp(recent[0].get("added_date")) if recent else stamp(date.today().isoformat())
    feed = f"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<title>XRAI4AEC: new papers</title>
<subtitle>Papers added to the XRAI4AEC database of XR and AI for architecture, engineering and construction.</subtitle>
<link href="{site_url}"/>
<link rel="self" href="{site_url}feed.xml"/>
<id>{site_url}</id>
<updated>{updated}</updated>
{chr(10).join(items)}
</feed>
"""
    (out_dir / "feed.xml").write_text(feed, encoding="utf-8")


def related_papers(entry, entries, k: int = 5) -> list[dict]:
    """Papers sharing the most sub-themes and specific tags with this one."""
    subs, tags = set(entry.get("subthemes") or []), set(entry.get("tags") or [])
    scored = []
    for other in entries:
        if other["id"] == entry["id"]:
            continue
        score = 3 * len(subs & set(other.get("subthemes") or [])) + len(tags & set(other.get("tags") or []))
        if score >= 4:
            scored.append((score, _year(other), other))
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    return [o for _, _, o in scored[:k]]


def related_html(entry, entries) -> str:
    items = related_papers(entry, entries)
    if not items:
        return ""
    return ('<h2>Related papers</h2><ul class="paper-related">'
            + "".join(f'<li><a href="{escape(o["id"], quote=True)}.html">{escape(o.get("title", ""))}</a> '
                      f'({escape(str(o.get("year", "")))})</li>' for o in items)
            + "</ul>")


def correction_html(entry) -> str:
    pid = escape(entry["id"], quote=True)
    issue_title = escape(quote(f"Correction: {entry['id']}", safe=""), quote=True)
    return (f'<p class="paper-detail-meta"><a href="{REPO_URL}/edit/main/data/papers/{pid}.yaml">Suggest a '
            f'correction</a> (edits this entry\'s file on GitHub) &middot; '
            f'<a href="{REPO_URL}/issues/new?title={issue_title}">report a problem</a></p>')


def subtheme_heatmap(entries) -> str:
    """Papers per sub-theme per year, as a colour-scaled HTML table."""
    years = sorted({_year(e) for e in entries if _year(e) >= 2016})
    counts = Counter((s, _year(e)) for e in entries for s in (e.get("subthemes") or []) if _year(e) >= 2016)
    peak = max(counts.values(), default=1)
    head = "".join(f"<th>{y}</th>" for y in years)
    rows = []
    for st in SUBTHEMES:
        cells = []
        for y in years:
            n = counts.get((st["name"], y), 0)
            alpha = 0 if not n else 0.12 + 0.78 * n / peak
            cells.append(f'<td style="background: rgba(23,114,208,{alpha:.2f}); color: {"#fff" if alpha > .5 else "inherit"}">'
                         f'{n or ""}</td>')
        rows.append(f'<tr><th class="row" scope="row">&sect;{st["section"]} {escape(st["name"])}</th>{"".join(cells)}</tr>')
    return (f'<table class="heatmap"><thead><tr><th></th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>'
            f'<p style="font-size:.8rem">Papers per sub-theme and year (2016 onward). Empty cells are gaps in the '
            f'database, which may be gaps in the literature.</p>')
