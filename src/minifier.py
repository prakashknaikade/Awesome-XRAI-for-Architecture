"""Optional asset minification.

Every function degrades to a no-op if its library is absent, so the build still
works on a machine that only has PyYAML installed. Install the full set with
`pip install -r requirements.txt`.
"""
from __future__ import annotations


def minify_css(css: str) -> str:
    try:
        from csscompressor import compress
    except ImportError:
        return css
    try:
        return compress(css)
    except Exception as exc:
        print(f"  WARNING: CSS minification skipped ({exc})")
        return css


def minify_js(js: str) -> str:
    try:
        from rjsmin import jsmin
    except ImportError:
        return js
    try:
        return jsmin(js)
    except Exception as exc:
        print(f"  WARNING: JS minification skipped ({exc})")
        return js


def minify_html(html: str) -> str:
    """Collapse HTML whitespace.

    <style> and <script> contents are already minified by the time this runs,
    so both are left alone here.
    """
    try:
        import minify_html as mh
    except ImportError:
        return html
    try:
        # keep_closing_tags / keep_html_and_head_opening_tags stop it stripping
        # optional tags, which would otherwise rewrite the document structure.
        return mh.minify(
            html,
            minify_css=False,
            minify_js=False,
            keep_closing_tags=True,
            keep_html_and_head_opening_tags=True,
        )
    except Exception as exc:
        print(f"  WARNING: HTML minification skipped ({exc})")
        return html
