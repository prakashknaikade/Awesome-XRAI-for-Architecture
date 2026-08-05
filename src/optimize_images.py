#!/usr/bin/env python3
"""Generate WebP versions of the paper thumbnails.

The originals stay put: the YAML keeps referencing .jpg, and the site
generator prefers the .webp sibling when one exists. That way this step is
optional -- if it has never been run, the build still works with the JPEGs.

Usage:
    python src/optimize_images.py [--quality 82] [--max-width 480] [--force]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
THUMBNAIL_DIR = REPO_ROOT / "assets" / "thumbnails"
SOURCE_SUFFIXES = {".jpg", ".jpeg", ".png"}


def convert(path: Path, quality: int, max_width: int, force: bool) -> tuple[int, int] | None:
    """Write path.webp; return (before, after) byte sizes, or None if skipped."""
    target = path.with_suffix(".webp")
    if target.exists() and not force and target.stat().st_mtime >= path.stat().st_mtime:
        return None

    with Image.open(path) as img:
        img = img.convert("RGB")
        # Cards render the thumbnail at 240px CSS width; 480 covers 2x displays.
        if img.width > max_width:
            height = round(img.height * max_width / img.width)
            img = img.resize((max_width, height), Image.LANCZOS)
        img.save(target, "WEBP", quality=quality, method=6)

    return path.stat().st_size, target.stat().st_size


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quality", type=int, default=82)
    ap.add_argument("--max-width", type=int, default=480)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dir", default=str(THUMBNAIL_DIR))
    args = ap.parse_args()

    directory = Path(args.dir)
    if not directory.is_dir():
        print(f"no such directory: {directory}", file=sys.stderr)
        return 1

    sources = sorted(p for p in directory.iterdir() if p.suffix.lower() in SOURCE_SUFFIXES)
    before_total = after_total = converted = 0

    for path in sources:
        result = convert(path, args.quality, args.max_width, args.force)
        if result is None:
            continue
        before, after = result
        before_total += before
        after_total += after
        converted += 1

    if converted:
        saved = before_total - after_total
        pct = saved / before_total * 100 if before_total else 0
        print(f"converted {converted} image(s): "
              f"{before_total / 1024:.0f} KB -> {after_total / 1024:.0f} KB "
              f"({pct:.0f}% smaller)")
    else:
        print(f"all {len(sources)} thumbnails already up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
