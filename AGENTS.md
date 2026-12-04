# AGENTS.md

Guidance for AI coding agents (and people) working in this repository: a curated database of
research on XR + AI for architecture, engineering and construction, and the static website
generated from it. The classification follows the survey at
https://doi.org/10.5281/zenodo.20283895.

## Setup and commands

```bash
pip install -r requirements-dev.txt     # Python 3.11+

python build.py --check     # validate the database (what CI gates on); changes nothing
python -m pytest -q         # tests
python build.py             # fill citations and derived fields, validate, build the site into _site/
python src/dev/verify_site.py _site     # browser checks (needs playwright + Chrome)
python src/dev/verify_editor.py         # the same for the web editor, with every write stubbed
```

`xrai.py` answers questions about the data. Add `--json` for machine-readable output:

```bash
python xrai.py search "scan to bim" --theme "Reality Capture and Digital Twins"
python xrai.py show kerbl20233d
python xrai.py check-duplicate 2308.04079        # exit 3 = already present
python xrai.py taxonomy
python xrai.py add 10.1016/j.autcon.2023.104745  # draft data/papers/<id>.yaml from arXiv/Crossref
python xrai.py check path/to/entry.yaml          # validate one entry, write nothing
python xrai.py suggest <id | file.yaml>          # classification suggestion from the configured LLM
python xrai.py review origin/main --suggest      # triage the entries a branch changes
python xrai.py discover "scan-to-BIM, last 6 months" --subtheme "..."   # find new candidates; writes nothing
python xrai.py queue <folder> [<folder>=borderline]   # candidate files into the editor's Bulk smart import
```

The same operations are exposed as MCP tools by `src/mcp_server.py`, which `.mcp.json`
registers for Claude Code.

## Layout

| Path | Role |
|---|---|
| `data/papers/<id>.yaml` | **The database.** One paper per file; the file name is the id. |
| `src/taxonomy.py` | The only place themes, sub-themes, types and tags are defined. |
| `schema/paper.schema.json` | Generated from the taxonomy by `src/schema.py`. Never edit by hand. |
| `src/database.py` | All reading and writing of paper files goes through here. |
| `src/validate_yaml.py` | The checks. |
| `src/generate.py`, `src/templates/`, `src/static/` | The site generator. |
| `src/web_editor_server.py`, `src/templates/editor.html` | The local web editor (`python editor.py`). |
| `src/metadata.py`, `src/registries.py` | Facts from arXiv/Crossref; OpenAlex, Semantic Scholar and Elsevier fill gaps (keys optional, see CONTRIBUTING.md). |
| `src/ingest.py`, `src/classify.py`, `src/llm.py` | Smart import and LLM classification suggestions (local Ollama by default). |
| `src/bulk_import.py` | Bulk smart import: a request becomes queries, arXiv/Crossref/OpenAlex are searched, candidates are screened. Writes nothing. |
| `src/propose.py` | Pull request (or, for maintainers, a checked commit to main) for saved papers. |
| `src/pages.py` | Theme pages, since-survey page, feed, related papers. |
| `src/maintenance.py` | Weekly upkeep reports (links, preprints, discovery). |
| `_site/` | Build output. Git-ignored. Never commit it. |

## Rules

- **Never invent bibliographic facts.** Title, authors, year, venue, DOI, arXiv id and abstract
  come from the paper or a registry (`xrai.py add` / the `draft_entry` tool use arXiv and
  Crossref). If you cannot verify a fact, leave the field out and say so.
- **Classification is a judgement; show your reasoning.** `primary_category` is exactly one of
  the six themes. `subthemes` is one or more of the fifteen (they may lie outside the theme).
  `tags` come from `src/taxonomy.py`. `type` is research, review, dataset, tool or case-study.
  Explain non-obvious choices in the pull request.
- **Scope:** read [SCOPE.md](SCOPE.md) before adding a paper.
- **Do not write `bibtex` by hand.** `python src/bibtex_sync.py` (run by `build.py`) fills it,
  keyed by the id.
- **Do not set `in_survey`** on new papers. It marks papers cited in v1 of the survey.
- **Ids** are first-author surname + year + first title word, lowercase ASCII
  (`muller2022instant`). If you must rename one, add the old id to `aliases` so its page redirects.
- **One concern per pull request.** Paper additions touch only `data/papers/` (and
  `assets/thumbnails/`). Those are reviewed fast. Anything touching code, workflows or the
  taxonomy gets a full review, so keep it separate.
- **Changing the taxonomy:** edit `src/taxonomy.py`, run `python src/schema.py`, and update
  every entry the change affects in the same pull request. `python build.py --check` must pass.
- **Changing code:** add or update tests in `tests/`. Paper metadata arrives through pull
  requests, so treat it as untrusted. Escape it in HTML; `script_json()` in `src/generate.py`
  covers JSON inside `<script>`.

## Definition of done

1. `python build.py --check` passes, and `python -m pytest -q` passes if you changed code.
2. No files under `_site/` or other generated output are staged.
3. The pull request description says what changed, why (for each added paper: one line on
   why it is in scope and how it was classified), and that an AI agent helped, if one did.

## Skills

`.claude/skills/` holds step-by-step procedures for the common tasks: `add-paper` and
`review-paper-pr`.
