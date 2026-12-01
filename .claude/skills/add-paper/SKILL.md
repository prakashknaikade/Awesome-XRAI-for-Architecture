---
name: add-paper
description: Add one or more research papers to the XRAI4AEC database (data/papers/) from an arXiv id, DOI, URL or title, with verified metadata, classification by the survey's themes and sub-themes, and a passing validation. Use when asked to add, include or contribute a paper to this repository.
---

# Add a paper

Work through these steps for each paper. Stop and ask the user at any point where facts cannot
be verified or scope is unclear.

## 1. Already in?

```bash
python xrai.py check-duplicate "<doi | arXiv id | URL | title>"
```

Exit code 3 means it is present: report the existing id and stop. (MCP: `check_duplicate`.)

## 2. Scope

Read `SCOPE.md`. If the paper fails the test, tell the user why and stop, unless they insist,
in which case note it as borderline in the pull request.

## 3. Facts

For an arXiv id or a DOI:

```bash
python xrai.py add <arXiv id/URL | DOI/DOI URL>
```

This writes `data/papers/<id>.yaml` with facts from arXiv/Crossref and blank classification.
(MCP: `draft_entry` returns the same draft without writing.)

For anything else (publisher page, report, project page), write the file yourself. Take the
title, authors, year and abstract from the source. Never fill a field from memory. Prefer
`doi` / `arxiv_id` whenever they exist, since duplicate detection relies on them. Abstracts
from Crossref are sometimes truncated or missing; fetch the real one from the paper's page if so.

## 4. Classify

```bash
python xrai.py taxonomy
```

- `primary_category`: the one theme the paper mainly contributes to.
- `subthemes`: every survey sub-theme it substantially addresses (usually 1-3), in any theme.
- `tags`: the specific methods, data and tasks, from the taxonomy only. Include the group label
  of each group you draw from (for example `3D Reconstruction` alongside `NeRF`).
- `type`: research, review, dataset, tool or case-study.

Look at a few similar entries for calibration: `python xrai.py search "<key terms>"`.
Leave `bibtex` empty and do not set `in_survey`.

## 5. Check and build

```bash
python xrai.py check data/papers/<id>.yaml
python build.py          # fills the citation, validates, builds _site/
```

Fix every error. Read the warnings; a sub-theme outside the paper's own theme is allowed but
should be deliberate.

## 6. Hand over

Show the user the final file and a one-line justification each for scope and classification.
If asked to open a pull request: put only `data/papers/<id>.yaml` (and any thumbnail) on a
branch, and state in the description that an AI agent prepared the entry and which facts came
from which source.
