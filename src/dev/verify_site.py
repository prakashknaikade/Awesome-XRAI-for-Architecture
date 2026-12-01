#!/usr/bin/env python3
"""Browser-driven verification for the generated site.

Dev tooling only -- not part of the build and not shipped to _site/.
Drives the system Chrome via Playwright (no browser download needed).

    pip install playwright
    python src/dev/verify_site.py [site_dir]

Checks, per page:
  * every request succeeds (no 4xx/5xx, no failed loads)
  * no console errors and no uncaught exceptions
  * screenshots in light/dark x desktop/mobile for visual diff
  * keyboard operability of the filter controls
  * filter state survives a URL round-trip
  * the filter row fits its window (one row on desktops, no overflow on phones)
  * dropdown buttons agree with their filters; abstracts survive a failed download
"""
from __future__ import annotations

import argparse
import functools
import json
import http.server
import socket
import socketserver
import sys
import threading
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sys.exit("playwright is not installed. Run: pip install playwright")

REPO_ROOT = Path(__file__).resolve().parents[2]


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve(directory: Path) -> tuple[str, socketserver.TCPServer]:
    """Start a background static server on a free port."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    handler = functools.partial(QuietHandler, directory=str(directory))
    httpd = socketserver.TCPServer(("127.0.0.1", port), handler)
    httpd.allow_reuse_address = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{port}", httpd


class Report:
    def __init__(self) -> None:
        self.failures: list[str] = []
        self.notes: list[str] = []

    def check(self, ok: bool, label: str, detail: str = "") -> bool:
        if ok:
            print(f"  PASS  {label}")
        else:
            print(f"  FAIL  {label}" + (f"\n          {detail}" if detail else ""))
            self.failures.append(label)
        return ok

    def note(self, text: str) -> None:
        print(f"  ..    {text}")
        self.notes.append(text)


# Third-party beacons abort whenever a page is closed mid-flight. That is noise
# about the analytics vendor, not a defect in the site being tested.
THIRD_PARTY_NOISE = (
    "google-analytics.com",
    "googletagmanager.com",
    "analytics.google.com",
)


def is_noise(url: str) -> bool:
    return any(host in url for host in THIRD_PARTY_NOISE)


def collect_page_problems(page):
    """Attach listeners that record network and console problems."""
    bad_responses: list[str] = []
    failed_requests: list[str] = []
    console_errors: list[str] = []
    page_errors: list[str] = []

    def on_response(resp):
        if resp.status >= 400 and not is_noise(resp.url):
            bad_responses.append(f"{resp.status} {resp.url}")

    def on_failed(req):
        if not is_noise(req.url):
            failed_requests.append(f"{req.failure} {req.url}")

    def on_console(msg):
        if msg.type == "error" and not is_noise(msg.text):
            console_errors.append(msg.text)

    page.on("response", on_response)
    page.on("requestfailed", on_failed)
    page.on("console", on_console)
    page.on("pageerror", lambda e: page_errors.append(str(e)))
    return bad_responses, failed_requests, console_errors, page_errors


def scroll_through(page) -> None:
    """Force every lazily-loaded image to be requested."""
    page.evaluate(
        """async () => {
            const step = window.innerHeight;
            const total = document.body.scrollHeight;
            for (let y = 0; y < total; y += step) {
                window.scrollTo(0, y);
                await new Promise(r => setTimeout(r, 25));
            }
            window.scrollTo(0, 0);
        }"""
    )
    page.wait_for_timeout(600)


def check_page(browser, base_url: str, path: str, report: Report, shots: Path) -> None:
    url = f"{base_url}/{path}".rstrip("/")
    print(f"\n[{path or 'index.html'}]")

    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    bad, failed, console_errors, page_errors = collect_page_problems(page)

    page.goto(url, wait_until="networkidle")
    scroll_through(page)

    report.check(not bad, "no 4xx/5xx responses", "\n          ".join(bad[:10]))
    report.check(not failed, "no failed requests", "\n          ".join(failed[:10]))
    report.check(not page_errors, "no uncaught exceptions", "\n          ".join(page_errors[:5]))
    report.check(not console_errors, "no console errors", "\n          ".join(console_errors[:5]))

    context.close()

    # Screenshots across theme x viewport
    for scheme in ("light", "dark"):
        for label, size in (("desktop", (1440, 900)), ("mobile", (375, 812))):
            ctx = browser.new_context(
                viewport={"width": size[0], "height": size[1]}, color_scheme=scheme
            )
            p = ctx.new_page()
            p.goto(url, wait_until="networkidle")
            p.wait_for_timeout(300)
            name = (path or "index.html").replace("/", "_").replace(".html", "")
            p.screenshot(path=str(shots / f"{name}-{scheme}-{label}.png"), full_page=False)
            ctx.close()
    report.note(f"screenshots written to {shots}")


def check_index_behaviour(browser, base_url: str, report: Report) -> None:
    print("\n[index.html behaviour]")
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    _, _, console_errors, page_errors = collect_page_problems(page)
    page.goto(f"{base_url}/index.html", wait_until="networkidle")

    total = page.locator(".paper-row").count()
    report.check(total > 0, f"cards present ({total})")

    visible_before = int(page.locator("#visibleCount").inner_text())
    report.check(visible_before == total, f"all cards visible initially ({visible_before}/{total})")

    # Search narrows the list
    page.fill("#searchInput", "reconstruction")
    page.wait_for_timeout(400)
    narrowed = int(page.locator("#visibleCount").inner_text())
    report.check(0 < narrowed < total, f"search narrows results ({narrowed} of {total})")

    # Year dropdown must not mutate while typing
    year_options = page.locator("#yearFilter option").count()
    page.fill("#searchInput", "reconstruction of")
    page.wait_for_timeout(400)
    report.check(
        page.locator("#yearFilter option").count() == year_options,
        "year dropdown stable while typing",
    )

    # URL reflects filter state
    page.fill("#searchInput", "nerf")
    page.wait_for_timeout(400)
    url_with_state = page.url
    report.check("search=nerf" in url_with_state, "filter state written to URL", url_with_state)

    # Round-trip that URL in a fresh context
    expected = int(page.locator("#visibleCount").inner_text())
    ctx2 = browser.new_context()
    p2 = ctx2.new_page()
    p2.goto(url_with_state, wait_until="networkidle")
    p2.wait_for_timeout(500)
    restored = int(p2.locator("#visibleCount").inner_text())
    report.check(restored == expected, f"URL round-trip restores state ({restored} vs {expected})")
    ctx2.close()

    # Clear All resets everything
    page.click('[data-action="clear-all"]')
    page.wait_for_timeout(400)
    report.check(
        int(page.locator("#visibleCount").inner_text()) == total,
        "Clear All restores every card",
    )

    # Empty state appears when nothing matches
    page.fill("#searchInput", "zzzzzznotapaper")
    page.wait_for_timeout(400)
    report.check(page.locator("#noResults").is_visible(), "empty state shown when no matches")
    page.click('[data-action="clear-all"]')
    page.wait_for_timeout(300)

    # Tag filters must be reachable and operable by keyboard
    tag = page.locator(".tag-filter").first
    if tag.count():
        tag.focus()
        focused_tag = page.evaluate(
            "() => document.activeElement && document.activeElement.classList.contains('tag-filter')"
        )
        report.check(focused_tag, "tag filter is focusable")
        if focused_tag:
            page.keyboard.press("Enter")
            page.wait_for_timeout(300)
            report.check(
                tag.get_attribute("aria-pressed") == "true",
                "Enter activates tag filter (aria-pressed)",
                f"aria-pressed={tag.get_attribute('aria-pressed')}",
            )
            page.click('[data-action="clear-all"]')
            page.wait_for_timeout(300)

    check_bibtex(page, report)

    report.check(not page_errors, "no exceptions during interaction", "; ".join(page_errors[:5]))
    report.check(not console_errors, "no console errors during interaction", "; ".join(console_errors[:5]))
    context.close()


def check_bibtex(page, report: Report) -> None:
    """Per-paper dialog, keyboard dismissal, and bulk export of a selection."""
    btn = page.locator(".bibtex-btn").first
    if not btn.count():
        report.check(False, "BibTeX buttons rendered")
        return
    report.check(True, f"BibTeX buttons rendered ({page.locator('.bibtex-btn').count()})")

    btn.scroll_into_view_if_needed()
    btn.click()
    page.wait_for_timeout(600)

    dlg = page.locator("#bibtexDialog")
    report.check(dlg.is_visible(), "BibTeX dialog opens")

    content = page.locator("#bibtexContent").input_value()
    report.check(content.strip().startswith("@"), "dialog holds a BibTeX entry", content[:80])

    expected_id = btn.get_attribute("data-paper-id")
    report.check(
        f"{{{expected_id}," in content.replace(" ", ""),
        "citation key equals the paper id",
        f"expected {expected_id} in: {content[:80]}",
    )

    # Native <dialog> must close on Escape and hand focus back
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    report.check(not dlg.is_visible(), "Escape closes the dialog")
    report.check(
        page.evaluate("() => document.activeElement?.classList.contains('bibtex-btn')"),
        "focus returns to the trigger",
    )

    # Bulk export over a selection of three
    page.evaluate("() => { if (!window.state.isSelectionMode) toggleSelectionMode(); }")
    page.wait_for_timeout(200)
    boxes = page.locator(".paper-row.visible .selection-checkbox")
    for i in range(min(3, boxes.count())):
        boxes.nth(i).check(force=True)
    page.wait_for_timeout(300)

    page.click("#bibtexSelected")
    page.wait_for_timeout(600)
    bulk = page.locator("#bibtexContent").input_value()
    report.check(
        bulk.count("@") >= 3 and dlg.is_visible(),
        f"bulk export contains 3 entries (found {bulk.count('@')})",
    )
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)


def relative_luminance(rgb: tuple[float, float, float]) -> float:
    def channel(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(x) for x in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg: str, bg: str) -> float:
    def parse(css):
        nums = [float(n) for n in css.replace("rgba(", "").replace("rgb(", "")
                .rstrip(")").split(",")[:3]]
        return tuple(nums)
    l1, l2 = relative_luminance(parse(fg)), relative_luminance(parse(bg))
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def check_theme_contrast(browser, base_url: str, report: Report) -> None:
    """Card text must stay readable in both themes.

    Guards a specific failure mode: the palette tokens live in several blocks
    of equal CSS specificity, so a token can lose its dark value and leave light
    text on a white card without anything else looking wrong.
    """
    print("\n[theme contrast]")
    for scheme in ("light", "dark"):
        ctx = browser.new_context(color_scheme=scheme, viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        page.goto(f"{base_url}/index.html", wait_until="networkidle")
        colors = page.evaluate(
            """() => {
                const g = el => getComputedStyle(el);
                const card = document.querySelector('.paper-card');
                return {
                    cardBg: g(card).backgroundColor,
                    bodyBg: g(document.body).backgroundColor,
                    title: g(document.querySelector('.paper-title-link')).color,
                    authors: g(document.querySelector('.paper-authors')).color,
                };
            }"""
        )
        for label, fg in (("title", colors["title"]), ("authors", colors["authors"])):
            ratio = contrast_ratio(fg, colors["cardBg"])
            report.check(ratio >= 4.5, f"{scheme}: card {label} contrast {ratio:.1f}:1 >= 4.5",
                         f"{fg} on {colors['cardBg']}")
        # A dark page with a white card is the signature of a lost token
        page_dark = relative_luminance(tuple(
            float(n) for n in colors["bodyBg"].replace("rgb(", "").rstrip(")").split(",")[:3])) < 0.5
        card_dark = relative_luminance(tuple(
            float(n) for n in colors["cardBg"].replace("rgb(", "").rstrip(")").split(",")[:3])) < 0.5
        report.check(page_dark == card_dark,
                     f"{scheme}: card and page backgrounds agree",
                     f"body {colors['bodyBg']} vs card {colors['cardBg']}")
        ctx.close()


def check_paper_page(browser, base_url: str, site_dir: Path, report: Report) -> None:
    """One generated paper page: structured data, canonical, landmarks, BibTeX."""
    papers = sorted((site_dir / "papers").glob("*.html")) if (site_dir / "papers").is_dir() else []
    # papers/ also holds redirect stubs for former ids; those are not paper pages.
    papers = [p for p in papers if 'http-equiv="refresh"' not in p.read_text(encoding="utf-8")[:600]]
    if not papers:
        report.check(False, "per-paper pages generated")
        return
    report.check(True, f"per-paper pages generated ({len(papers)})")

    sample = papers[len(papers) // 2]
    print(f"\n[papers/{sample.name}]")
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    bad, failed, console_errors, page_errors = collect_page_problems(page)
    page.goto(f"{base_url}/papers/{sample.name}", wait_until="networkidle")

    report.check(not bad, "no 4xx/5xx responses", "\n          ".join(bad[:5]))
    report.check(not failed, "no failed requests", "\n          ".join(failed[:5]))
    report.check(not page_errors, "no uncaught exceptions", "; ".join(page_errors[:3]))
    report.check(not console_errors, "no console errors", "; ".join(console_errors[:3]))

    # Structured data must parse and describe this paper
    ld = page.evaluate(
        "() => document.querySelector('script[type=\"application/ld+json\"]')?.textContent"
    )
    try:
        data = json.loads(ld or "")
        ok = data.get("@type") == "ScholarlyArticle" and bool(data.get("headline"))
        report.check(ok, "ScholarlyArticle JSON-LD parses", str(data.get("@type")))
        report.check(bool(data.get("author")), f"JSON-LD lists authors ({len(data.get('author', []))})")
    except Exception as exc:
        report.check(False, "ScholarlyArticle JSON-LD parses", str(exc))

    canonical = page.evaluate("() => document.querySelector('link[rel=canonical]')?.href")
    report.check(bool(canonical and sample.stem in canonical), "canonical points at this page", str(canonical))

    for selector, label in (("main", "<main> landmark"), ("header", "<header> landmark"),
                            ("footer", "<footer> landmark"), ("article", "<article> element"),
                            (".bibtex-block", "inline BibTeX block"),
                            (".paper-detail-abstract", "abstract as body text")):
        report.check(page.locator(selector).count() > 0, label)

    report.check(page.locator("h1").count() == 1, "exactly one h1")
    context.close()


def check_new_controls(browser, base_url: str, report: Report) -> None:
    """Sort, deep search, and tag search."""
    print("\n[index.html controls]")
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    _, _, console_errors, page_errors = collect_page_problems(page)
    page.goto(f"{base_url}/index.html", wait_until="networkidle")

    total = page.locator(".paper-row").count()

    # Sorting must reorder without losing cards
    first_before = page.locator(".paper-row.visible").first.get_attribute("data-id")
    page.select_option("#sortSelect", "title")
    page.wait_for_timeout(500)
    first_after = page.locator(".paper-row.visible").first.get_attribute("data-id")
    report.check(first_before != first_after, "sort reorders the list")
    report.check(int(page.locator("#visibleCount").inner_text()) == total,
                 "sort keeps every card")
    # Compare with localeCompare, the same collation the sort uses -- Python's
    # codepoint ordering disagrees with it on case and punctuation.
    out_of_order = page.evaluate(
        """() => {
            const t = [...document.querySelectorAll('.paper-row.visible .paper-title-link')]
                .map(a => a.textContent.trim().toLowerCase());
            for (let i = 1; i < t.length; i++) {
                if (t[i - 1].localeCompare(t[i]) > 0) return [t[i - 1], t[i]];
            }
            return null;
        }"""
    )
    report.check(out_of_order is None, "title sort is alphabetical",
                 f"{out_of_order[0][:50]!r} sorted before {out_of_order[1][:50]!r}"
                 if out_of_order else "")

    page.select_option("#sortSelect", "newest")
    page.wait_for_timeout(400)

    # Deep search is on by default, so the placeholder's promise of searching
    # abstracts and tags holds. Unchecking narrows back to title + authors.
    report.check(page.is_checked("#deepSearchToggle"), "deep search on by default")
    report.check(
        "abstract" in (page.get_attribute("#searchInput", "placeholder") or "").lower(),
        "search placeholder mentions abstracts",
        page.get_attribute("#searchInput", "placeholder") or "",
    )

    page.fill("#searchInput", "diffusion")
    page.wait_for_timeout(400)
    deep = int(page.locator("#visibleCount").inner_text())
    page.uncheck("#deepSearchToggle")
    page.wait_for_timeout(400)
    shallow = int(page.locator("#visibleCount").inner_text())
    report.check(deep > shallow, f"deep search covers more than title+authors ({shallow} -> {deep})")
    page.check("#deepSearchToggle")
    page.click('[data-action="clear-all"]')
    page.wait_for_timeout(300)

    # Tag search narrows the pill list
    pills_before = page.locator(".tag-filter:not([hidden])").count()
    page.fill("#tagSearchInput", "energy")
    page.wait_for_timeout(400)
    pills_after = page.locator(".tag-filter:not([hidden])").count()
    report.check(0 < pills_after < pills_before,
                 f"tag search narrows pills ({pills_before} -> {pills_after})")

    # The help card's Expand/Collapse control must not move when the card opens,
    # or closing it again means chasing the button down the page.
    toggle = """() => { const r = document.querySelector('.filter-info-toggle').getBoundingClientRect();
                        return { x: Math.round(r.left), y: Math.round(r.top) }; }"""
    before = page.evaluate(toggle)
    page.click(".filter-info-header")
    page.wait_for_timeout(450)
    after = page.evaluate(toggle)
    report.check(before == after, "help toggle stays put when expanding",
                 f"{before} -> {after}")
    page.click(".filter-info-header")
    page.wait_for_timeout(350)
    report.check(page.evaluate("() => !document.querySelector('.filter-info-card').open"),
                 "clicking the same spot collapses it again")

    # Native select popups follow color-scheme, not our CSS variables.
    for theme in ("light", "dark", "auto"):
        page.evaluate(f"document.documentElement.setAttribute('data-theme','{theme}')")
        page.wait_for_timeout(120)
        scheme = page.evaluate(
            "() => getComputedStyle(document.documentElement).colorScheme")
        expected = {"light": "light", "dark": "dark", "auto": "light dark"}[theme]
        report.check(scheme == expected, f"color-scheme declared for '{theme}' theme",
                     f"got {scheme!r}, expected {expected!r}")
    page.evaluate("document.documentElement.setAttribute('data-theme','auto')")

    check_dropdowns(page, report)

    report.check(not page_errors, "no exceptions", "; ".join(page_errors[:3]))
    report.check(not console_errors, "no console errors", "; ".join(console_errors[:3]))
    context.close()


FILTER_ROW_JS = """() => {
    const bar = document.querySelector('search.filters');
    const items = [bar.querySelector('.search-wrapper'), ...bar.querySelectorAll('.select-wrap')];
    const rects = items.map(el => el.getBoundingClientRect());
    const edge = bar.getBoundingClientRect();
    return {
        tops: rects.map(r => Math.round(r.top)),
        widths: rects.map(r => Math.round(r.width)),
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        inside: rects.every(r => r.left >= edge.left - 1 && r.right <= edge.right + 1),
        bar: Math.round(edge.width),
    };
}"""


def check_filter_row(browser, base_url: str, report: Report) -> None:
    """The search-and-filter row at different window sizes.

    Each dropdown used to carry a min-width equal to its longest option (568px
    for sub-themes), so the row needed about 1900px and wrapped on ordinary
    desktops; the widths were also frozen at whatever the window was on load.
    """
    print("\n[filter row layout]")

    def measure(width: int, resize_to: int | None = None, action: str | None = None) -> dict:
        context = browser.new_context(viewport={"width": width, "height": 900})
        page = context.new_page()
        page.goto(f"{base_url}/index.html", wait_until="networkidle")
        if resize_to:
            page.set_viewport_size({"width": resize_to, "height": 900})
            page.wait_for_timeout(250)
        if action:
            page.evaluate(action)
            page.wait_for_timeout(300)
        result = page.evaluate(FILTER_ROW_JS)
        context.close()
        return result

    sizes = {width: measure(width) for width in (1280, 1440, 1920)}
    for width, m in sizes.items():
        report.check(len(set(m["tops"])) == 1, f"{width}px: search and the five dropdowns share one row",
                     f"tops {m['tops']}, widths {m['widths']}")

    narrow = measure(1024)
    report.check(len(set(narrow["tops"])) == 2 and narrow["widths"][0] >= narrow["bar"] - 1
                 and len(set(narrow["tops"][1:])) == 1,
                 "1024px: search takes a row, the dropdowns share the next",
                 f"tops {narrow['tops']}, widths {narrow['widths']}")

    for width in (375, 600):
        m = measure(width)
        report.check(m["overflow"] <= 0 and m["inside"], f"{width}px: nothing wider than the screen",
                     f"overflow {m['overflow']}px, widths {m['widths']} in a {m['bar']}px bar")

    resized = measure(1920, resize_to=1280)
    report.check(resized["widths"] == sizes[1280]["widths"],
                 "resizing gives the same row as loading at that size",
                 f"{resized['widths']} vs {sizes[1280]['widths']}")

    pick_longest = """() => {
        const s = document.getElementById('subthemeFilter');
        const longest = [...s.options].reduce((a, b) => b.textContent.length > a.textContent.length ? b : a);
        s.value = longest.value;
        s.dispatchEvent(new Event('change', { bubbles: true }));
    }"""
    chosen = measure(1280, action=pick_longest)
    report.check(chosen["widths"] == sizes[1280]["widths"],
                 "choosing a long value does not change any control's width",
                 f"{chosen['widths']} vs {sizes[1280]['widths']}")


def check_filter_labels(browser, base_url: str, report: Report) -> None:
    """A dropdown's button must agree with its filter after the value is set
    from code: removing a chip, Clear All, and a filter restored from the URL."""
    print("\n[dropdown labels]")
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    page.goto(f"{base_url}/index.html", wait_until="networkidle")

    def label(select_id: str) -> str:
        return page.inner_text(f"#{select_id}-button").strip()

    def choose_second_option(select_id: str) -> str:
        value = page.evaluate(
            """(id) => { const s = document.getElementById(id);
                         s.value = s.options[1].value;
                         s.dispatchEvent(new Event('change', { bubbles: true }));
                         return s.options[1].textContent; }""", select_id)
        page.wait_for_timeout(300)
        return value

    category = choose_second_option("categoryFilter")
    scoped_years = page.locator("#yearFilter option").count()
    year = choose_second_option("yearFilter")
    report.check(label("categoryFilter") == category and label("yearFilter") == year,
                 "buttons show the chosen category and year")

    page.click(".active-filter-chip[data-type=year]")
    page.wait_for_timeout(300)
    report.check(label("yearFilter") == "All Years", "removing the year chip resets its button",
                 label("yearFilter"))

    year = choose_second_option("yearFilter")
    page.click(".active-filter-chip[data-type=category]")
    page.wait_for_timeout(300)
    report.check(label("categoryFilter") == "All Categories", "removing the category chip resets its button",
                 label("categoryFilter"))
    report.check(label("yearFilter") == year, "removing the category chip keeps the year", label("yearFilter"))
    report.check(page.locator("#yearFilter option").count() >= scoped_years,
                 "removing the category chip restores the full year list")

    choose_second_option("categoryFilter")
    page.click('[data-action="clear-all"]')
    page.wait_for_timeout(350)
    report.check(label("categoryFilter") == "All Categories" and label("yearFilter") == "All Years",
                 "Clear All resets the category and year buttons",
                 f"{label('categoryFilter')} / {label('yearFilter')}")

    year = page.evaluate("() => document.querySelector('#yearFilter').options[1].value")
    page.goto(f"{base_url}/index.html?year={year}", wait_until="networkidle")
    page.wait_for_timeout(300)
    report.check(label("yearFilter") == year, "a year restored from the URL shows on its button",
                 f"button '{label('yearFilter')}', filter '{year}'")
    context.close()


def check_abstracts(browser, base_url: str, report: Report) -> None:
    """Abstracts are fetched on demand; a slow or failed download must not
    leave the cards broken for the rest of the visit."""
    print("\n[abstracts on demand]")
    state = "() => { const a = document.querySelector('.paper-abstract'); " \
            "return { text: a.textContent.length, shown: a.classList.contains('show') }; }"

    # A failed download, then a working one
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    page.goto(f"{base_url}/index.html", wait_until="networkidle")
    page.route("**/assets/abstracts.json", lambda route: route.abort())
    toggle = page.locator(".abstract-toggle").first
    toggle.click()
    page.wait_for_timeout(400)
    after_failure = page.evaluate(state)
    report.check(after_failure["text"] == 0 and not after_failure["shown"],
                 "a failed download writes nothing into the card", str(after_failure))
    report.check(page.locator("#toastHost.show").count() == 1, "a failed download is reported to the reader")

    page.unroute("**/assets/abstracts.json")
    toggle.click()
    page.wait_for_timeout(600)
    after_retry = page.evaluate(state)
    report.check(after_retry["text"] > 20 and after_retry["shown"],
                 "the next click downloads the abstracts again", str(after_retry))
    context.close()

    # The same for search, which reads the abstracts too
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    page.goto(f"{base_url}/index.html", wait_until="networkidle")
    indexed_text = "() => window.__FILTER_INDEX.entries.reduce((n, e) => n + e.full.length, 0)"
    without_abstracts = page.evaluate(indexed_text)
    page.route("**/assets/abstracts.json", lambda route: route.abort())
    page.fill("#searchInput", "reconstruction")
    page.wait_for_timeout(500)
    page.unroute("**/assets/abstracts.json")
    page.fill("#searchInput", "reconstruction of")
    page.wait_for_timeout(700)
    with_abstracts = page.evaluate(indexed_text)
    report.check(with_abstracts > without_abstracts,
                 "search picks the abstracts up after a failed download",
                 f"{without_abstracts} characters indexed before, {with_abstracts} after")
    context.close()

    # Two quick clicks while the file is still on its way
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    page.goto(f"{base_url}/index.html", wait_until="networkidle")

    def slowly(route):
        page.wait_for_timeout(600)
        route.continue_()

    page.route("**/assets/abstracts.json", slowly)
    page.locator(".abstract-toggle").first.dblclick()
    page.wait_for_timeout(1500)
    after_double = page.evaluate(state)
    report.check(after_double["text"] > 20 and after_double["shown"],
                 "a double click while loading still shows the abstract", str(after_double))
    context.close()


def check_dropdowns(page, report: Report) -> None:
    """The in-page dropdowns that replaced the native <select> popups.

    The native popup was truncating its own list on some displays, hiding
    options entirely; these assertions are what stop that regressing.
    """
    page.click('[data-action="clear-all"]')
    page.wait_for_timeout(350)
    total = int(page.locator("#visibleCount").inner_text())

    # The chevron is an SVG data URI. The CSS minifier strips whitespace inside
    # data URIs, which turned "<svg xmlns=..." into "<svgxmlns=..." and left
    # every dropdown without its arrow.
    chevron_draws = page.evaluate(
        """async () => {
            const css = getComputedStyle(document.getElementById('categoryFilter-button')).backgroundImage;
            const img = new Image();
            img.src = css.slice(5, -2);
            try { await img.decode(); } catch (e) { return false; }
            return img.naturalWidth > 0;
        }"""
    )
    report.check(chevron_draws, "dropdown chevron is a drawable image")

    native_count = page.evaluate(
        "() => document.querySelectorAll('#categoryFilter option').length")
    page.click("#categoryFilter-button")
    page.wait_for_timeout(300)

    shown = page.locator("#categoryFilter-list .select-option").count()
    report.check(shown == native_count,
                 f"dropdown renders every option ({shown}/{native_count})")

    geometry = page.evaluate(
        """() => { const r = document.querySelector('#categoryFilter-list').getBoundingClientRect();
                   return { fits: r.bottom <= innerHeight + 1 && r.top >= -1,
                            bottom: Math.round(r.bottom), vh: innerHeight }; }"""
    )
    report.check(geometry["fits"], "dropdown stays inside the viewport",
                 f"bottom {geometry['bottom']} vs viewport {geometry['vh']}")

    # Selecting must drive the real <select> and therefore the filtering
    page.click("#categoryFilter-list .select-option:nth-child(2)")
    page.wait_for_timeout(600)
    narrowed = int(page.locator("#visibleCount").inner_text())
    report.check(0 < narrowed < total, f"selecting a category filters ({narrowed} of {total})")
    report.check("category=" in page.url, "category selection reaches the URL")
    report.check(
        page.evaluate("() => document.querySelector('#categoryFilter').value") ==
        page.inner_text("#categoryFilter-button").strip(),
        "native select and trigger label agree",
    )

    # The year list is rebuilt per category; the custom list must follow
    counts = page.evaluate(
        """() => ({ custom: document.querySelectorAll('#yearFilter-list .select-option').length,
                    native: document.querySelectorAll('#yearFilter option').length })"""
    )
    report.check(counts["custom"] == counts["native"],
                 f"year dropdown re-syncs after rescoping ({counts['custom']}/{counts['native']})")

    # Keyboard: open, move, commit, and hand focus back
    page.click('[data-action="clear-all"]')
    page.wait_for_timeout(350)
    page.focus("#categoryFilter-button")
    page.keyboard.press("ArrowDown")
    page.wait_for_timeout(200)
    report.check(page.get_attribute("#categoryFilter-button", "aria-expanded") == "true",
                 "ArrowDown opens the dropdown")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    page.wait_for_timeout(500)
    report.check(int(page.locator("#visibleCount").inner_text()) < total,
                 "keyboard selection filters")
    report.check(page.evaluate("() => document.activeElement.id") == "categoryFilter-button",
                 "focus returns to the trigger after choosing")

    page.click('[data-action="clear-all"]')
    page.wait_for_timeout(350)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("site_dir", nargs="?", default=str(REPO_ROOT))
    parser.add_argument("--shots", default=None, help="directory for screenshots")
    args = parser.parse_args()

    site_dir = Path(args.site_dir).resolve()
    shots = Path(args.shots) if args.shots else site_dir / ".verify-shots"
    shots.mkdir(parents=True, exist_ok=True)

    base_url, httpd = serve(site_dir)
    print(f"serving {site_dir} at {base_url}")
    report = Report()

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")
            for path in ("index.html", "analytics.html"):
                if (site_dir / path).exists():
                    check_page(browser, base_url, path, report, shots)
            check_index_behaviour(browser, base_url, report)
            check_new_controls(browser, base_url, report)
            check_filter_row(browser, base_url, report)
            check_filter_labels(browser, base_url, report)
            check_abstracts(browser, base_url, report)
            check_theme_contrast(browser, base_url, report)
            check_paper_page(browser, base_url, site_dir, report)
            browser.close()
    finally:
        httpd.shutdown()

    print("\n" + "=" * 60)
    if report.failures:
        print(f"{len(report.failures)} check(s) FAILED:")
        for f in report.failures:
            print(f"  - {f}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
