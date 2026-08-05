"""Shared YAML writing for the paper database.

Both editors write the database, and both need multi-line values (BibTeX
entries, and abstracts that carry newlines) emitted as literal blocks. The
default dumper folds them into a single quoted line full of \\n escapes, which
is unreadable in the file and produces a whole-file diff on every save.
"""
from __future__ import annotations

from pathlib import Path

import yaml

# Fields that must never be written as a flow/quoted scalar when multi-line.
BLOCK_FIELDS = ("bibtex", "abstract")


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
    """SafeDumper that keeps multi-line strings readable."""


PaperDumper.add_representer(str, _represent_str)


def dump_papers(path: str | Path, papers: list[dict]) -> None:
    """Write the paper list to `path`."""
    with Path(path).open("w", encoding="utf-8") as handle:
        yaml.dump(
            papers,
            handle,
            Dumper=PaperDumper,
            sort_keys=False,
            allow_unicode=True,
            width=100,
        )


def papers_missing_bibtex(papers: list[dict]) -> list[str]:
    """Ids of entries with no citation. validate_yaml.py rejects these."""
    return [
        str(p.get("id", "?"))
        for p in papers
        if not str(p.get("bibtex") or "").strip()
    ]
