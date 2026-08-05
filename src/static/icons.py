"""Inline SVG icon sprite.

Replaces the Font Awesome CDN stylesheet, which was a render-blocking
third-party request plus a webfont download for the 24 glyphs this site
actually uses. These are a consistent 24x24 stroke set drawn in-house, so
there is no external dependency and nothing to keep in sync with a CDN.

Icon names keep their historic `fa-*` spelling so the existing markup and the
JS that builds buttons at runtime read the same as before.
"""

# viewBox is 0 0 24 24 for every icon; the sprite sets the shared stroke
# presentation so each symbol only carries geometry.
ICON_PATHS: dict[str, str] = {
    "arrow-up": '<path d="M12 19V5"/><path d="m5 12 7-7 7 7"/>',
    "arrow-down": '<path d="M12 5v14"/><path d="m19 12-7 7-7-7"/>',
    "magnifying-glass": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.6-3.6"/>',
    "chart-column": '<path d="M3 3v18h18"/><path d="M8 17v-5"/><path d="M13 17V8"/><path d="M18 17v-8"/>',
    "check": '<path d="m4 12 5 5L20 6"/>',
    "circle-half-stroke": '<circle cx="12" cy="12" r="9"/><path d="M12 3v18a9 9 0 0 0 0-18Z" fill="currentColor" stroke="none"/>',
    "compass": '<circle cx="12" cy="12" r="9"/><path d="m15.5 8.5-2 5-5 2 2-5Z"/>',
    "copy": '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/>',
    "download": '<path d="M12 3v12"/><path d="m7 11 5 5 5-5"/><path d="M4 20h16"/>',
    "eye": '<path d="M2 12s3.6-6 10-6 10 6 10 6-3.6 6-10 6-10-6-10-6Z"/><circle cx="12" cy="12" r="3"/>',
    "file-lines": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z"/><path d="M14 3v5h5"/><path d="M9 13h6"/><path d="M9 17h6"/>',
    "filter": '<path d="M3 5h18l-7 8v6l-4 2v-8Z"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18 14 14 0 0 1 0-18Z"/>',
    "heart": '<path d="M12 20s-7-4.4-7-9.4A4 4 0 0 1 12 8a4 4 0 0 1 7-.6c0 5-7 12.6-7 12.6Z"/>',
    "list-check": '<path d="M10 6h11"/><path d="M10 12h11"/><path d="M10 18h11"/><path d="m3 6 1.5 1.5L7 5"/><path d="m3 12 1.5 1.5L7 11"/><path d="m3 18 1.5 1.5L7 17"/>',
    "moon": '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z"/>',
    "quote-right": '<path d="M10 7H5a1 1 0 0 0-1 1v4a1 1 0 0 0 1 1h4v1a3 3 0 0 1-3 3"/><path d="M20 7h-5a1 1 0 0 0-1 1v4a1 1 0 0 0 1 1h4v1a3 3 0 0 1-3 3"/>',
    "share": '<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.6 10.6 6.8-4"/><path d="m8.6 13.4 6.8 4"/>',
    "sitemap": '<rect x="9" y="3" width="6" height="5" rx="1"/><rect x="2" y="16" width="6" height="5" rx="1"/><rect x="16" y="16" width="6" height="5" rx="1"/><path d="M12 8v4"/><path d="M5 16v-2h14v2"/>',
    "sun": '<circle cx="12" cy="12" r="4.5"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="M4.2 4.2l1.4 1.4"/><path d="M18.4 18.4l1.4 1.4"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="M4.2 19.8l1.4-1.4"/><path d="M18.4 5.6l1.4-1.4"/>',
    "tags": '<path d="M11 3H4a1 1 0 0 0-1 1v7l9 9 7-7-9-9Z"/><circle cx="7.5" cy="7.5" r="1.3" fill="currentColor" stroke="none"/><path d="m15 3 6 6-2 2"/>',
    "times": '<path d="M6 6 18 18"/><path d="M18 6 6 18"/>',
    "trash": '<path d="M4 7h16"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M6 7l1 13a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-13"/><path d="M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>',
    # Brand mark: solid fill rather than the shared stroke presentation.
    "github": '<path fill="currentColor" stroke="none" d="M12 2a10 10 0 0 0-3.16 19.49c.5.09.68-.22.68-.48l-.01-1.7c-2.78.6-3.37-1.34-3.37-1.34-.45-1.16-1.11-1.47-1.11-1.47-.91-.62.07-.6.07-.6 1 .07 1.53 1.03 1.53 1.03.89 1.53 2.34 1.09 2.91.83.09-.65.35-1.09.63-1.34-2.22-.25-4.56-1.11-4.56-4.94 0-1.09.39-1.98 1.03-2.68-.1-.25-.45-1.27.1-2.65 0 0 .84-.27 2.75 1.02a9.5 9.5 0 0 1 5 0c1.91-1.29 2.75-1.02 2.75-1.02.55 1.38.2 2.4.1 2.65.64.7 1.03 1.59 1.03 2.68 0 3.84-2.34 4.69-4.57 4.94.36.31.68.92.68 1.85l-.01 2.75c0 .26.18.58.69.48A10 10 0 0 0 12 2Z"/>',
}

# Historic aliases so existing markup keeps working.
ALIASES = {"trash-can": "trash", "close": "times"}


def build_sprite() -> str:
    """Return the hidden <svg> sprite to inline at the top of <body>."""
    symbols = []
    for name, geometry in ICON_PATHS.items():
        symbols.append(
            f'<symbol id="icon-{name}" viewBox="0 0 24 24" fill="none" '
            f'stroke="currentColor" stroke-width="1.9" stroke-linecap="round" '
            f'stroke-linejoin="round">{geometry}</symbol>'
        )
    for alias, target in ALIASES.items():
        symbols.append(f'<symbol id="icon-{alias}" viewBox="0 0 24 24">'
                       f'<use href="#icon-{target}"/></symbol>')
    return ('<svg xmlns="http://www.w3.org/2000/svg" class="icon-sprite" '
            'aria-hidden="true" focusable="false">' + "".join(symbols) + '</svg>')


def icon_names() -> set[str]:
    return set(ICON_PATHS) | set(ALIASES)
