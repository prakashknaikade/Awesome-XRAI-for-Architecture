"""The paper database: one YAML file per entry, under data/papers/.

The database used to be a single 870 KB YAML list. Every contribution rewrote
that one file, so any two pull requests conflicted. Each paper now lives in
`data/papers/<id>.yaml`, which makes adding a paper a one-file change and lets
unrelated additions merge independently.

Everything that reads or writes papers goes through this module, so the file
layout, the key order and the YAML style are decided in exactly one place.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data" / "papers"

# Key order inside a file: identity, classification, content, links,
# housekeeping, and the long BibTeX block last so it never pushes the fields a
# reviewer cares about off the first screen.
FIELD_ORDER = (
    "id", "title", "authors", "year", "publication_date", "date_source",
    "primary_category", "subthemes", "type", "tags", "xr", "lifecycle",
    "abstract",
    "paper", "doi", "arxiv_id", "project_page", "code", "video",
    "thumbnail", "added_date", "in_survey", "aliases",
    "bibtex",
)

# Written even when empty, so a missing value is visible to the validator
# instead of silently disappearing from the file.
REQUIRED_FIELDS = (
    "id", "title", "authors", "year", "primary_category", "subthemes", "type", "tags",
    "abstract", "paper", "bibtex",
)

# Optional text fields the generator, the editor and the date fixer read
# without checking for presence. Files omit them when empty; load_papers()
# puts the empty string back so callers see the same shape as before.
OPTIONAL_TEXT_FIELDS = (
    "publication_date", "date_source", "project_page", "code", "video", "added_date",
)

URL_FIELDS = ("paper", "project_page", "code", "video")

ID_RE = re.compile(r"^[a-z0-9]+$")
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
ARXIV_ID_RE = re.compile(r"^\d{4}\.\d{4,5}$")


class DatabaseError(Exception):
    """The files under data/papers/ cannot be read as a database."""


# --------------------------------------------------------------------------
# ids
# --------------------------------------------------------------------------

# Letters that Unicode decomposition leaves untouched but that have an
# accepted ASCII spelling.
_TRANSLITERATE = str.maketrans({
    "ø": "o", "Ø": "O", "ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE",
    "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "þ": "th",
    "Þ": "Th", "ı": "i",
})


_NAME_SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}


def now_stamp() -> str:
    """The value for a new entry's added_date: the current time in UTC.

    Stored without an offset, as it always has been. It used to be the local
    time of whoever added the paper, which the Atom feed then published as UTC,
    putting new papers hours into the future or the past.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def ascii_fold(text) -> str:
    """Best-effort ASCII spelling: 'Lützow' -> 'Lutzow', 'Çelen' -> 'Celen'."""
    text = str(text or "").translate(_TRANSLITERATE)
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def slug(text) -> str:
    """Lowercase ASCII letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", ascii_fold(text).lower())


def derive_id(entry: dict, taken=()) -> str | None:
    """surname + year + first title word, e.g. 'kerbl20233d'.

    The id is the file name, the BibTeX citation key and the paper's page URL,
    so it is plain ASCII. Returns None while the entry lacks an author, a year
    or a title. `taken` holds ids already in use; a clash gets a numeric suffix.
    """
    authors = entry.get("authors") or ""
    if isinstance(authors, list):
        authors = ", ".join(str(a) for a in authors)
    # First author: up to the first comma, semicolon or " and ".
    first = re.split(r"[,;]|\s+and\s+", str(authors).strip(), maxsplit=1)[0]
    # "Billie F. Spencer Jr." is Spencer, not Jr.
    names = [t for t in first.split() if slug(t) and slug(t) not in _NAME_SUFFIXES]
    surname = slug(names[-1]) if names else ""
    year = re.sub(r"[^0-9]", "", str(entry.get("year") or ""))[:4]
    word = next((slug(w) for w in str(entry.get("title") or "").split() if slug(w)), "")

    if not (surname and year and word):
        return None

    base = f"{surname}{year}{word}"
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = f"{base}{n}", n + 1
    return candidate


# --------------------------------------------------------------------------
# reading
# --------------------------------------------------------------------------

def paper_path(paper_id: str, directory: Path | str = DATA_DIR) -> Path:
    return Path(directory) / f"{paper_id}.yaml"


def read_database(directory: Path | str = DATA_DIR) -> tuple[list[dict], list[str]]:
    """Every entry, plus every file-level problem met on the way.

    A problem here means the file cannot be trusted as an entry at all: it does
    not parse, it is not a mapping, or its `id` disagrees with its file name.
    The validator reports these alongside the per-field checks.
    """
    directory = Path(directory)
    papers: list[dict] = []
    problems: list[str] = []

    for path in sorted(directory.glob("*.yaml")):
        rel = f"{directory.name}/{path.name}"
        try:
            entry = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            problems.append(f"{rel}: not valid YAML ({str(exc).splitlines()[0]})")
            continue
        if not isinstance(entry, dict):
            problems.append(f"{rel}: must contain one paper as a mapping, not a list")
            continue
        if str(entry.get("id") or "") != path.stem:
            problems.append(
                f"{rel}: id is '{entry.get('id')}' but the file is named '{path.stem}'. "
                f"The file name must be the id."
            )
            continue
        papers.append(entry)

    return papers, problems


def load_papers(directory: Path | str = DATA_DIR, *, fill_defaults: bool = True) -> list[dict]:
    """All papers, sorted by id. Raises DatabaseError if any file is unusable."""
    papers, problems = read_database(directory)
    if problems:
        raise DatabaseError("\n".join(problems))
    if fill_defaults:
        for entry in papers:
            for field in OPTIONAL_TEXT_FIELDS:
                if entry.get(field) is None:
                    entry[field] = ""
    return papers


def database_version(directory: Path | str = DATA_DIR) -> str:
    """A fingerprint of every paper file's name and content.

    The editor hands it out with the database and sends it back with a save.
    If the two differ, the files changed in between (a `git pull`, a build,
    another tab), and saving the page's older copy would undo that.
    """
    import hashlib
    digest = hashlib.sha256()
    for path in sorted(Path(directory).glob("*.yaml")):
        digest.update(path.name.encode("utf-8") + b"\0")
        digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()[:20]


# --------------------------------------------------------------------------
# writing
# --------------------------------------------------------------------------

def _block_safe(text: str) -> bool:
    """Can this be emitted as a literal block without altering it?

    YAML literal blocks cannot preserve a line that ends in whitespace, so a
    value containing one has to keep the default (quoted) style. Rewriting it
    to fit would mean the writer silently edits the data it was given.
    """
    return not any(line != line.rstrip() for line in text.split("\n"))


def _represent_str(dumper, data):
    if "\n" in data and _block_safe(data):
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")
    return dumper.represent_scalar("tag:yaml.org,2002:str", data)


class PaperDumper(yaml.SafeDumper):
    """SafeDumper that keeps multi-line strings (BibTeX, abstracts) readable."""


PaperDumper.add_representer(str, _represent_str)


def _is_empty(value) -> bool:
    return value is None or value == "" or value == []


def canonical(entry: dict) -> dict:
    """The entry as it is stored: known keys in order, empty optionals dropped.

    Keys this module does not know are kept, after the known ones, so nothing a
    contributor wrote is silently discarded; the validator reports them.
    """
    out: dict = {}
    for field in FIELD_ORDER:
        value = entry.get(field)
        if _is_empty(value) and field not in REQUIRED_FIELDS:
            continue
        if field in ("tags", "subthemes", "xr", "lifecycle"):
            value = list(value or [])
        elif value is None:
            value = ""
        elif field == "year":
            value = str(value)
        out[field] = value
    for field in sorted(set(entry) - set(FIELD_ORDER)):
        if not _is_empty(entry[field]):
            out[field] = entry[field]
    return out


def dump_entry(entry: dict) -> str:
    return yaml.dump(
        canonical(entry),
        Dumper=PaperDumper,
        sort_keys=False,
        allow_unicode=True,
        width=100,
    )


def write_paper(entry: dict, directory: Path | str = DATA_DIR) -> bool:
    """Write one entry to <directory>/<id>.yaml. Returns True if the file changed."""
    paper_id = str(entry.get("id") or "")
    if not ID_RE.match(paper_id):
        raise DatabaseError(
            f"cannot write a paper with id '{paper_id}': "
            f"ids are lowercase ASCII letters and digits"
        )
    path = paper_path(paper_id, directory)
    if path.exists():
        try:
            current = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError:
            current = None
        # Compare what the file says, not how it is laid out. A hand-written
        # file that is formatted differently but carries the same data is left
        # alone, so a save never produces a formatting-only diff.
        if isinstance(current, dict) and canonical(current) == canonical(entry):
            return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_entry(entry), encoding="utf-8")
    return True


def save_papers(papers: list[dict], directory: Path | str = DATA_DIR) -> dict[str, list[str]]:
    """Make the directory hold exactly `papers`.

    Used by the editor, which edits the database as a whole. Unchanged entries
    are left untouched on disk, so a save that edits one paper is a one-file
    diff. Files for ids no longer present are removed.
    """
    directory = Path(directory)
    keep = {str(p.get("id")) for p in papers}
    written = [str(p["id"]) for p in papers if write_paper(p, directory)]
    removed = []
    for path in sorted(directory.glob("*.yaml")):
        if path.stem not in keep:
            path.unlink()
            removed.append(path.stem)
    return {"written": written, "removed": removed}


# --------------------------------------------------------------------------
# identifiers used for duplicate detection
# --------------------------------------------------------------------------

def normalize_title(title) -> str:
    return re.sub(r"[^a-z0-9]", "", str(title or "").lower())


def normalize_url(url) -> str:
    url = str(url or "").lower().strip()
    url = re.sub(r"^https?://", "", url)
    url = re.sub(r"^www\.", "", url)
    url = url.rstrip("/")
    return url[:-4] if url.endswith(".pdf") else url
