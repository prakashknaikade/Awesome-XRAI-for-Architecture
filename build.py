#!/usr/bin/env python3
"""Build the site. One command instead of five.

    python build.py                # the usual: resolve citations, validate, build
    python build.py --check        # validate only, change nothing (what CI gates on)
    python build.py --serve        # build, then serve it at http://127.0.0.1:8000
    python build.py --offline      # skip arXiv/DOI lookups

Steps, in order:
  1. src/bibtex_sync.py       fill in any missing citations
  2. src/fill_derived.py      fill in missing sub-themes and types from the tags
  3. src/validate_yaml.py     the same checks CI runs
  4. src/schema.py            schema/paper.schema.json, from the taxonomy
  5. src/optimize_images.py   WebP versions of new thumbnails
  6. src/generate.py          index, per-paper pages, analytics, sitemap, 404, papers.json

The database is data/papers/ (one YAML file per paper). The site is written to
_site/, which is build output: it is not committed, and the deploy workflow
builds its own copy. Any failing step stops the build and says what to do.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent

GREEN, RED, YELLOW, DIM, RESET = "\033[32m", "\033[31m", "\033[33m", "\033[2m", "\033[0m"


def run(label: str, cmd: list[str], *, fatal: bool = True, hint: str = "") -> bool:
    print(f"{DIM}->{RESET} {label}")
    started = time.monotonic()
    result = subprocess.run(cmd, capture_output=True, text=True)
    elapsed = time.monotonic() - started

    if result.returncode == 0:
        tail = [ln for ln in result.stdout.strip().split("\n") if ln.strip()][-1:] or [""]
        print(f"   {GREEN}ok{RESET} {tail[0][:96]} {DIM}({elapsed:.1f}s){RESET}")
        return True

    print(f"   {RED}FAILED{RESET} {DIM}({elapsed:.1f}s){RESET}")
    for line in (result.stdout + result.stderr).strip().split("\n")[:25]:
        print(f"      {line}")
    if hint:
        print(f"   {YELLOW}{hint}{RESET}")
    if fatal:
        sys.exit(1)
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="validate only; write nothing")
    ap.add_argument("--serve", action="store_true", help="serve the build when done")
    ap.add_argument("--offline", action="store_true", help="no arXiv/DOI lookups")
    ap.add_argument("--out", default="_site", help="output directory (default: _site)")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()

    python = sys.executable
    print(f"\n{DIM}XRAI4AEC build{RESET}  {DIM}({python}){RESET}\n")

    if args.check:
        run("Validate database", [python, "src/validate_yaml.py"],
            hint="Fix the entries above, then re-run.")
        run("Check every paper has a citation", [python, "src/bibtex_sync.py", "--check"],
            hint="Run: python src/bibtex_sync.py")
        run("Check the JSON schema is current", [python, "src/schema.py", "--check"],
            hint="Run: python src/schema.py")
        print(f"\n{GREEN}Database is publishable.{RESET}\n")
        return 0

    sync = [python, "src/bibtex_sync.py"] + (["--offline"] if args.offline else [])
    run("Resolve missing BibTeX entries", sync, fatal=False,
        hint="Some citations are unresolved; validation below will name them.")

    run("Fill in missing sub-themes and types", [python, "src/fill_derived.py"], fatal=False)

    run("Validate database", [python, "src/validate_yaml.py"],
        hint="Fix the entries above, then re-run.")

    run("Refresh the JSON schema", [python, "src/schema.py"], fatal=False)

    run("Optimize thumbnails", [python, "src/optimize_images.py"], fatal=False)

    out = Path(args.out)
    run(f"Generate site into {out}/", [python, "src/generate.py", "--out", str(out)])

    stats_file = out / "stats.json"
    papers = json.loads(stats_file.read_text(encoding="utf-8"))["papers"] if stats_file.exists() else 0
    index = out / "index.html"
    size = index.stat().st_size / 1024 if index.exists() else 0
    print(f"\n{GREEN}Build complete.{RESET} {papers} papers, index {size:.0f} KB -> {out}/")
    print(f"{DIM}Next: python src/dev/verify_site.py {out}   (browser checks, needs playwright){RESET}\n")

    if args.serve:
        import http.server, socketserver, functools, webbrowser
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(out))
        with socketserver.TCPServer(("127.0.0.1", args.port), handler) as httpd:
            url = f"http://127.0.0.1:{args.port}"
            print(f"Serving {out}/ at {url}   (Ctrl+C to stop)\n")
            try:
                webbrowser.open(url)
            except Exception:
                pass
            try:
                httpd.serve_forever()
            except KeyboardInterrupt:
                print("\nstopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
