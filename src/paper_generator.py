from pathlib import Path
from typing import List
from datetime import datetime, date
import html
import json
import re

from paper_schema import Paper
from template_engine import TemplateEngine

# Matches ${key} first, then bare $key, in a single pass so that substituted
# content is never rescanned (paper titles and abstracts legitimately contain '$').
PLACEHOLDER_RE = re.compile(r'\$\{(\w+)\}|\$(\w+)')

PLACEHOLDER_IMAGE = "assets/thumbnails/placeholder.svg"


def esc(value) -> str:
    """Escape a value for use in HTML text or a quoted attribute."""
    return html.escape("" if value is None else str(value), quote=True)


class PaperCardGenerator:
    """Generates HTML for paper cards using templates."""

    # Placeholders whose values are already HTML and must not be escaped again.
    RAW_KEYS = frozenset({"tags_html", "links_html"})

    def __init__(self, templates_dir: Path, assets_root: Path | None = None):
        self.templates_dir = templates_dir
        self.template = TemplateEngine(templates_dir / 'paper_card.html')
        # Used to check that a referenced thumbnail actually exists on disk.
        self.assets_root = Path(assets_root) if assets_root else Path.cwd()
        self._dimension_cache: dict[str, tuple[int, int]] = {}
        # Read once. generate_card used to re-read this file for every paper.
        self._card_template = (templates_dir / 'paper_card.html').read_text(encoding='utf-8')

    def _resolve_thumbnail(self, paper: Paper) -> str:
        """Return the thumbnail to use, preferring a WebP sibling.

        src/optimize_images.py writes foo.webp next to foo.jpg. Preferring it
        here keeps that step optional: with no .webp on disk the build simply
        uses the original. Falls back to the placeholder when the referenced
        file does not exist at all.
        """
        thumb = getattr(paper, "thumbnail", None)
        if not thumb or str(thumb).lower() == 'none':
            return PLACEHOLDER_IMAGE

        path = Path(str(thumb))
        webp = path.with_suffix('.webp')
        if (self.assets_root / webp).exists():
            return webp.as_posix()
        if (self.assets_root / path).exists():
            return path.as_posix()
        return PLACEHOLDER_IMAGE

    def _thumbnail_dimensions(self, rel_path: str) -> tuple[int, int]:
        """Real pixel dimensions, so the browser reserves the right box (no CLS)."""
        if rel_path == PLACEHOLDER_IMAGE:
            return (240, 200)
        cached = self._dimension_cache.get(rel_path)
        if cached:
            return cached
        try:
            from PIL import Image
            with Image.open(self.assets_root / rel_path) as img:
                dims = (img.width, img.height)
        except Exception:
            dims = (240, 200)
        self._dimension_cache[rel_path] = dims
        return dims

    def _generate_link(self, url: str, icon: str, text: str, emoji: str = "") -> str:
        """Generate HTML for a paper link with icon and emoji."""
        if not url or str(url).lower() == 'none':
            return ""
        return (f'<a href="{esc(url)}" class="paper-link" target="_blank" rel="noopener">'
                f'{emoji} {text}</a>')

    def _generate_links(self, paper: Paper, card: bool = True) -> str:
        """Generate HTML for all paper links in specified order.

        On the index (card=True) the abstract is a toggle whose text is loaded
        on demand from assets/abstracts.json: abstracts were a quarter of the
        page. The paper page shows the abstract as body text, so it gets
        neither the toggle nor a second copy. It also gets no BibTeX or Share
        button: those are wired up by the index's scripts, which the paper page
        does not load, and it already has its own BibTeX block and its own URL.
        """
        links = []
        if getattr(paper, "paper", None) and paper.paper.lower() != 'none':
            links.append(self._generate_link(paper.paper, "file-alt", "Paper", "📄"))
        if getattr(paper, "project_page", None) and paper.project_page.lower() != 'none':
            links.append(self._generate_link(paper.project_page, "globe", "Project", "🌐"))
        if getattr(paper, "code", None) and paper.code.lower() != 'none':
            links.append(self._generate_link(paper.code, "code", "Code", "💻"))
        if getattr(paper, "video", None) and paper.video.lower() != 'none':
            links.append(self._generate_link(paper.video, "video", "Video", "🎥"))
        has_abstract = bool(getattr(paper, "abstract", None)) and str(paper.abstract).lower() != 'none'
        if card and has_abstract:
            links.append('<button type="button" class="abstract-toggle" aria-expanded="false">'
                         '📖 Show Abstract</button>')
        if card and getattr(paper, "id", None) and getattr(paper, "bibtex", None):
            links.append(f'<button type="button" class="bibtex-btn" data-paper-id="{esc(paper.id)}" '
                         f'title="Show BibTeX citation">📚 BibTeX</button>')
        if card and getattr(paper, "id", None):
            links.append(f'<button type="button" class="share-paper-btn" data-paper-id="{esc(paper.id)}" '
                         f'title="Copy direct link to clipboard">🔗 Share</button>')
        if card and has_abstract:
            links.append('<div class="paper-abstract" aria-live="polite"></div>')
        return "\n".join(links)

    # Back-compat alias used by older code
    _build_links_html = _generate_links

    def _parse_date(self, paper: Paper) -> date:
        for attr in ("publication_date", "pub_date", "date"):
            v = getattr(paper, attr, None)
            if not v:
                continue
            for fmt in ("%Y-%m-%d","%Y/%m/%d","%Y.%m.%d","%d-%m-%Y","%Y-%m","%Y"):
                try:
                    return datetime.strptime(v, fmt).date()
                except Exception:
                    continue
        try:
            return date(int(getattr(paper, "year", 0)), 1, 1)
        except Exception:
            return date(1900,1,1)

    def _authors_str(self, paper: Paper) -> str:
        a = getattr(paper, "authors", "")
        if isinstance(a, list):
            return ", ".join(a)
        return a or ""

    def _replace_placeholders(self, template: str, mapping: dict,
                              raw_keys: frozenset[str] | set[str] | None = None) -> str:
        """Replace $key and ${key} placeholders in a single pass.

        Values are HTML-escaped unless the key is in raw_keys (defaults to
        RAW_KEYS). A single pass matters: substituted titles and abstracts
        contain '$' (e.g. '$3.6\\times$' in LaTeX fragments), which a sequential
        str.replace would treat as a placeholder.
        """
        raw = self.RAW_KEYS if raw_keys is None else raw_keys

        def substitute(match: re.Match) -> str:
            key = match.group(1) or match.group(2)
            if key not in mapping:
                return match.group(0)  # leave unknown placeholders untouched
            value = mapping[key]
            return value if key in raw else esc(value)

        return PLACEHOLDER_RE.sub(substitute, template)

    def generate_card(self, paper: Paper, highlighted_tags=None) -> str:
        highlighted_tags = highlighted_tags or set()
        norm_highlight = {h.replace("&","and") for h in highlighted_tags}

        tag_spans = []
        for t in getattr(paper, "tags", []):
            is_h = (t in highlighted_tags) or (t.replace("&","and") in norm_highlight)
            tag_spans.append(f'<span class="paper-tag{" highlighted" if is_h else ""}">{esc(t)}</span>')
        tags_html = "".join(tag_spans)

        content = self._card_template

        thumbnail = self._resolve_thumbnail(paper)
        thumb_w, thumb_h = self._thumbnail_dimensions(thumbnail)

        authors_render = self._authors_str(paper)
        pub_date = (getattr(paper, "publication_date", "") or
                    getattr(paper, "pub_date", "") or
                    getattr(paper, "date", ""))

        mapping = {
            "id": getattr(paper, "id", ""),
            "title": getattr(paper, "title", ""),
            "authors": authors_render,
            "year": str(getattr(paper, "year", "")),
            "primary_category": getattr(paper, "primary_category", None) or "Uncategorized",
            "tags_json": json.dumps(getattr(paper, "tags", [])),
            "tags_html": tags_html,
            "links_html": self._generate_links(paper),
            "thumbnail": thumbnail,
            "thumb_width": str(thumb_w),
            "thumb_height": str(thumb_h),
            "pub_date": pub_date,
            "added_date": getattr(paper, "added_date", "") or "",
            "subthemes_json": json.dumps(getattr(paper, "subthemes", None) or []),
            "paper_type": getattr(paper, "type", None) or "research",
        }
        return self._replace_placeholders(content, mapping)

    def generate_cards(self, papers: List[Paper]) -> str:
        """Generate HTML for all paper cards (sorted newest first)."""
        def sort_key(p: Paper):
            d = self._parse_date(p)
            return (-d.toordinal(), self._authors_str(p).lower(), getattr(p, "title", "").lower())
        return "\n".join(self.generate_card(p) for p in sorted(papers, key=sort_key))