#!/usr/bin/env python3
"""Validate the paper database (data/papers/).

    python src/validate_yaml.py                    # every offline check, whole database
    python src/validate_yaml.py --urls             # ...plus: do the links of changed entries resolve?
    python src/validate_yaml.py --urls --against origin/main
    python src/validate_yaml.py --urls --all       # check the links of every entry (slow)

The offline checks are what CI gates on. They need no network, no token and no
third-party package beyond PyYAML, so they behave the same on a fork, in an
agent's sandbox and on the maintainer's machine.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from database import (ARXIV_ID_RE, DATA_DIR, DOI_RE, FIELD_ORDER, ID_RE, REPO_ROOT,  # noqa: E402
                      URL_FIELDS, normalize_title, normalize_url, read_database)
from taxonomy import (ALL_TAGS, LIFECYCLE_PHASES, PAPER_TYPES, PRIMARY_CATEGORIES,  # noqa: E402
                      SUBTHEME_NAMES, SUBTHEME_THEME, XR_MODALITIES)

# Shown to the reader, so it must also be non-empty.
REQUIRED_TEXT = ("title", "authors", "year", "primary_category", "abstract", "paper")

BIBTEX_HEAD_RE = re.compile(r"@(\w+)\s*\{\s*([^,]+),")
# An alias becomes the file name of a redirect page, so it cannot contain a
# path separator or whitespace. Old ids were hex or carried non-ASCII letters,
# both of which are fine here.
ALIAS_RE = re.compile(r"^[^\s/\\]+$")
# Anything XML 1.0 cannot carry: control characters other than tab and the
# line breaks. They come along with text copied out of a PDF, cannot be seen in
# review, and one of them in a title or abstract makes feed.xml unparseable.
UNPUBLISHABLE_CHAR_RE = re.compile(r"[^\x09\x0A\x0D\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]")


def validate_structure(papers: list[dict], file_problems: list[str] | None = None) -> list[str]:
    """Every offline check. Returns one message per problem."""
    errors = list(file_problems or [])
    this_year = date.today().year

    for entry in papers:
        pid = str(entry.get("id") or "")
        where = f"Entry {pid}"

        if not ID_RE.match(pid):
            errors.append(f"{where}: id must be lowercase ASCII letters and digits "
                          f"(surname + year + first title word, e.g. kerbl20233d)")

        unknown = sorted(set(entry) - set(FIELD_ORDER))
        if unknown:
            errors.append(f"{where}: unknown field(s) {unknown}. Known fields: {', '.join(FIELD_ORDER)}")

        for field in REQUIRED_TEXT:
            if not str(entry.get(field) or "").strip():
                errors.append(f"{where}: missing required field '{field}'")

        for field, value in entry.items():
            texts = [v for v in (value if isinstance(value, list) else [value]) if isinstance(v, str)]
            found = next(filter(None, map(UNPUBLISHABLE_CHAR_RE.search, texts)), None)
            if found:
                errors.append(f"{where}: {field} contains a control character (U+{ord(found.group()):04X}), "
                              f"usually left behind by copying text out of a PDF. Remove it.")

        year = str(entry.get("year") or "").strip()
        if year and not (re.fullmatch(r"\d{4}", year) and 1900 <= int(year) <= this_year + 1):
            errors.append(f"{where}: year '{year}' is not a four-digit year between 1900 and {this_year + 1}")

        category = entry.get("primary_category")
        if category and category not in PRIMARY_CATEGORIES:
            errors.append(f"{where}: primary_category '{category}' is not one of the themes in "
                          f"src/taxonomy.py: {PRIMARY_CATEGORIES}")

        subthemes = entry.get("subthemes")
        if not isinstance(subthemes, list) or not subthemes:
            errors.append(f"{where}: needs at least one sub-theme (a YAML list). "
                          f"Run: python build.py, which fills it in from the tags, then check it.")
        else:
            unknown_sub = [s for s in subthemes if s not in SUBTHEME_NAMES]
            if unknown_sub:
                errors.append(f"{where}: sub-theme(s) not in src/taxonomy.py: {unknown_sub}")
            if len(set(subthemes)) != len(subthemes):
                errors.append(f"{where}: repeated sub-theme(s)")

        kind = entry.get("type")
        if kind is None or kind == "":
            errors.append(f"{where}: missing required field 'type' ({', '.join(PAPER_TYPES)}). "
                          f"Run: python build.py, which fills it in from the tags.")
        elif kind not in PAPER_TYPES:
            errors.append(f"{where}: type '{kind}' is not one of {PAPER_TYPES}")

        for field, allowed in (("xr", XR_MODALITIES), ("lifecycle", LIFECYCLE_PHASES)):
            values = entry.get(field)
            if values is None:
                continue
            if not isinstance(values, list) or any(v not in allowed for v in values) or len(set(values)) != len(values):
                errors.append(f"{where}: {field} must be a list of distinct values from {allowed}")
            elif field == "xr" and "none" in values and len(values) > 1:
                errors.append(f"{where}: xr cannot be 'none' and something else")

        if "in_survey" in entry and not isinstance(entry["in_survey"], bool):
            errors.append(f"{where}: in_survey must be true or false")

        tags = entry.get("tags")
        if not isinstance(tags, list) or not tags:
            errors.append(f"{where}: needs at least one tag (a YAML list)")
        else:
            # Checked against the taxonomy alone. This used to accept any tag
            # already present in the database, which included the entry being
            # checked, so a misspelt tag validated itself.
            unknown_tags = [t for t in tags if t not in ALL_TAGS]
            if unknown_tags:
                errors.append(f"{where}: tag(s) not in src/taxonomy.py: {unknown_tags}. "
                              f"Use an existing tag, or add the new one to the taxonomy in the same change.")
            if len(set(tags)) != len(tags):
                errors.append(f"{where}: repeated tag(s)")

        for field in URL_FIELDS:
            value = str(entry.get(field) or "").strip()
            if value and not re.match(r"https?://\S+$", value):
                errors.append(f"{where}: {field} must be a single http(s) URL, got '{value[:60]}'")

        doi = entry.get("doi")
        if doi and not DOI_RE.match(str(doi)):
            errors.append(f"{where}: doi '{doi}' should be the bare identifier, e.g. 10.1145/3304181.3304198")
        arxiv_id = entry.get("arxiv_id")
        if arxiv_id and not ARXIV_ID_RE.match(str(arxiv_id)):
            errors.append(f"{where}: arxiv_id '{arxiv_id}' should look like 2308.04079 (no version suffix)")

        aliases = entry.get("aliases")
        if aliases is not None and (
            not isinstance(aliases, list) or not all(isinstance(a, str) and ALIAS_RE.match(a) for a in aliases)
        ):
            errors.append(f"{where}: aliases must be a list of former ids")

        thumbnail = str(entry.get("thumbnail") or "")
        # Exactly one file name below the directory: the path is later used to
        # copy the file into a commit, so it must not be able to climb out.
        if thumbnail and not re.fullmatch(r"assets/thumbnails/[A-Za-z0-9][A-Za-z0-9._-]*", thumbnail):
            errors.append(f"{where}: thumbnail must be a file directly under assets/thumbnails/ "
                          f"(letters, digits, '.', '_' and '-' only), got '{thumbnail[:80]}'")

        bibtex = str(entry.get("bibtex") or "").strip()
        if not bibtex:
            errors.append(f"{where}: no bibtex entry. Run: python src/bibtex_sync.py")
        else:
            head = BIBTEX_HEAD_RE.match(bibtex)
            if not head:
                errors.append(f"{where}: bibtex is not a well-formed entry")
            elif head.group(2).strip() != pid:
                errors.append(f"{where}: bibtex citation key is '{head.group(2).strip()}', expected '{pid}'. "
                              f"Run: python src/bibtex_sync.py --refresh")
            elif bibtex.count("{") != bibtex.count("}"):
                errors.append(f"{where}: bibtex has unbalanced braces")

    errors.extend(_cross_entry_checks(papers))
    return errors


def _cross_entry_checks(papers: list[dict]) -> list[str]:
    """The same paper twice, and aliases that would shadow a live page."""
    errors: list[str] = []

    def duplicates(label: str, key) -> None:
        seen: dict[str, str] = {}
        for entry in papers:
            value = key(entry)
            if not value:
                continue
            if value in seen:
                errors.append(f"Entry {entry.get('id')}: same {label} as entry {seen[value]} "
                              f"-- is this the same paper?")
            else:
                seen[value] = str(entry.get("id"))

    duplicates("title", lambda e: normalize_title(e.get("title")))
    duplicates("paper URL", lambda e: normalize_url(e.get("paper")))
    duplicates("DOI", lambda e: str(e.get("doi") or "").lower())
    duplicates("arXiv id", lambda e: str(e.get("arxiv_id") or ""))

    ids = {str(e.get("id")) for e in papers}
    alias_owner: dict[str, str] = {}
    for entry in papers:
        for alias in entry.get("aliases") or []:
            if not isinstance(alias, str):
                continue
            if alias in ids:
                errors.append(f"Entry {entry.get('id')}: alias '{alias}' is the id of another paper")
            elif alias in alias_owner:
                errors.append(f"Entry {entry.get('id')}: alias '{alias}' is already claimed by {alias_owner[alias]}")
            else:
                alias_owner[alias] = str(entry.get("id"))
    return errors


def classification_warnings(papers: list[dict]) -> list[str]:
    """Worth a second look, but not wrong: no sub-theme inside the paper's own theme."""
    return [
        f"Entry {e.get('id')}: none of its sub-themes {e.get('subthemes')} belongs to its theme "
        f"'{e.get('primary_category')}'. Is the theme right?"
        for e in papers
        if isinstance(e.get("subthemes"), list) and e.get("subthemes")
        and not any(SUBTHEME_THEME.get(s) == e.get("primary_category") for s in e["subthemes"])
    ]


def thumbnail_warnings(papers: list[dict]) -> list[str]:
    """Cosmetic: the site falls back to a placeholder, so this never fails a build."""
    return [
        f"Entry {e.get('id')}: thumbnail {e['thumbnail']} does not exist (the placeholder will be shown)"
        for e in papers
        if e.get("thumbnail") and not (REPO_ROOT / str(e["thumbnail"])).exists()
    ]


# --------------------------------------------------------------------------
# link checks (network; opt-in)
# --------------------------------------------------------------------------

def changed_ids(against: str, data_dir: Path) -> set[str]:
    """Ids of entries added or modified relative to `against`, including uncommitted work."""
    def git(*args: str) -> list[str]:
        result = subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True)
        return [line for line in result.stdout.splitlines() if line.strip()] if result.returncode == 0 else []

    rel = data_dir.resolve().relative_to(REPO_ROOT).as_posix()
    base = (git("merge-base", against, "HEAD") or [against])[0]
    names = git("-c", "core.quotepath=off", "diff", "--name-only", "--diff-filter=AMR", base, "--", rel)
    names += git("-c", "core.quotepath=off", "ls-files", "--others", "--exclude-standard", "--", rel)
    return {Path(name).stem for name in names if name.endswith(".yaml")}


def check_url(session, url: str) -> str | None:
    """None if the URL answers, otherwise why not."""
    import requests

    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
        "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8",
    }
    try:
        response = session.head(url, headers=headers, timeout=30, allow_redirects=True)
        # Plenty of publishers refuse HEAD outright.
        if response.status_code in (400, 403, 405):
            response = session.get(url, headers=headers, timeout=30, allow_redirects=True, stream=True)
            response.close()
        if response.status_code >= 400:
            return f"returns HTTP {response.status_code}"
        return None
    except requests.Timeout:
        return "timed out"
    except requests.RequestException as exc:
        return f"could not be reached ({type(exc).__name__})"


def validate_urls(papers: list[dict]) -> list[str]:
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry

    session = requests.Session()
    adapter = HTTPAdapter(max_retries=Retry(
        total=3, backoff_factor=1, status_forcelist=[408, 429, 500, 502, 503, 504],
        allowed_methods=["HEAD", "GET"]))
    session.mount("http://", adapter)
    session.mount("https://", adapter)

    errors = []
    for entry in papers:
        for field in URL_FIELDS:
            url = str(entry.get(field) or "").strip()
            if not url:
                continue
            print(f"  {entry['id']}: checking {field} {url}")
            problem = check_url(session, url)
            if problem:
                errors.append(f"Entry {entry['id']}: {field} {problem}: {url}")
            time.sleep(1)  # be polite
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=str(DATA_DIR), help="directory holding one YAML file per paper")
    ap.add_argument("--urls", action="store_true", help="also check that links resolve (network)")
    ap.add_argument("--against", default="origin/main",
                    help="with --urls: check entries changed relative to this ref (default: origin/main)")
    ap.add_argument("--all", action="store_true", help="with --urls: check every entry")
    ap.add_argument("--structure-only", action="store_true",
                    help="accepted for backwards compatibility; offline checks are the default")
    args = ap.parse_args()

    data_dir = Path(args.data)
    papers, file_problems = read_database(data_dir)
    errors = validate_structure(papers, file_problems)

    for warning in classification_warnings(papers) + thumbnail_warnings(papers):
        print(f"warning: {warning}")

    if args.urls and not errors:
        targets = papers if args.all else [p for p in papers if p["id"] in changed_ids(args.against, data_dir)]
        print(f"checking the links of {len(targets)} entr{'y' if len(targets) == 1 else 'ies'}"
              + ("" if args.all else f" changed relative to {args.against}"))
        errors.extend(validate_urls(targets))

    if errors:
        print(f"\n❌ {len(errors)} validation error(s):")
        for error in errors:
            print(f"  {error}")
        return 1

    print(f"✅ {len(papers)} entries passed validation")
    return 0


if __name__ == "__main__":
    sys.exit(main())
