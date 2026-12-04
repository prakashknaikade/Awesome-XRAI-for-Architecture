# Contributing Guide

Thank you for your interest in contributing to the **Awesome XRAI for Architecture** repository! This document will guide you through the contribution process.

## 🚨 Important: All contributions require approval

All changes to this repository must be reviewed and approved by the repository maintainer before being merged. This ensures quality and consistency of the research database.

## 🤝 How to Contribute

### For External Contributors (Recommended)

1. **Fork the repository** on GitHub

2. **Clone your fork locally:**

    ```bash
    git clone https://github.com/YOUR_USERNAME/Awesome-XRAI-for-Architecture.git
    cd Awesome-XRAI-for-Architecture
    ```

3. **Create a new branch for your contribution:**

   ```bash
   git checkout -b add-new-papers
   # or
   git checkout -b fix-paper-info
   ```

4. **Make your changes** (see sections below)

5. **Push to your fork:**

    ```bash
    git push origin add-new-papers
    ```

6. **Create a Pull Request** on GitHub

7. **Wait for review and approval** - The maintainer will review your changes

8. **Address any feedback** if requested

9. **Your PR will be merged** after approval

### For Repository Collaborators

If you have been added as a collaborator:

1. **Clone the repository:**

   ```bash
   git clone https://github.com/prakashknaikade/Awesome-XRAI-for-Architecture.git
   cd Awesome-XRAI-for-Architecture
   ```

2. **Create a new branch:**

   ```bash
   git checkout -b your-feature-branch
   ```

3. **Make changes and create a Pull Request** (never push directly to `main`)

## Adding Papers

The database is the directory [`data/papers/`](data/papers/): **one YAML file per paper**,
named after the paper's id. Adding a paper means adding one file, so your pull request
cannot conflict with anyone else's.

### Method 1: Using the Web-Based Editor (Recommended)

This runs a local web application that lets you manage papers from any browser.

1. Install dependencies:

    ```bash
    pip install -r requirements.txt
    ```

2. Run the editor:

    ```bash
    python editor.py
    ```

3. Open your browser and navigate to the address shown in the terminal (usually `http://localhost:8000`).

4. Use the web interface to:
   - **Smart import**: paste a paper link, DOI or arXiv id, or drop in a PDF, and press
     **Analyze**. The facts (title, authors, year, abstract, identifiers) come from
     arXiv/Crossref or the publisher's page, with a badge showing where each came from. A
     local language model suggests the theme, sub-themes, type, tags, XR modality and
     lifecycle phases, each backed by a quote from the abstract. **Apply suggestion** copies
     it into the form; change anything you disagree with. Saving is blocked until you tick
     *I have checked every field against the paper*.
   - **Bulk smart import**: describe a topic in your own words (&ldquo;language-model agents
     that author or check BIM models, last 6 months&rdquo;), pick the survey sub-themes it
     should cover, or both, and press **Find papers**. See
     [Bulk smart import](#bulk-smart-import) below.
   - Add papers by hand, edit, delete or filter existing entries.
   - Leave the **BibTeX** field blank if you don't have the citation to hand &mdash; see below.

   The model runs on your machine through [Ollama](https://ollama.com) (free; nothing leaves
   your computer). Install it, then run `ollama pull gemma4` once. To use another model or
   provider:

   ```bash
   export XRAI_LLM_MODEL=gemma4:31b                      # another local model
   export XRAI_LLM_BASE_URL=https://api.openai.com/v1    # or any OpenAI-compatible endpoint
   export XRAI_LLM_API_KEY=...                           #   (OpenRouter, vLLM, LM Studio, ...)
   ```

   Without a model, Smart import still fills in the facts; you choose the classification.
   On 42 human-labelled entries, `gemma4` picked the same theme 71% of the time
   (`gemma4:31b`: 76%). Use the suggestion as a starting point, not an answer.
   (`python src/dev/benchmark_classifier.py` reruns that comparison for any model.)

5. Click **Save Database**. That runs the whole pipeline for you:

   1. writes `data/papers/<id>.yaml` for each paper you changed (and only those),
   2. resolves any missing **BibTeX** entries (`src/bibtex_sync.py`),
   3. validates the database the same way CI does (`src/validate_yaml.py`),
   4. converts new thumbnails to WebP (`src/optimize_images.py`),
   5. rebuilds the site preview in `_site/`.

   If validation fails, the editor says so instead of reporting success, and the
   terminal prints exactly which entries are wrong. Fix them and save again.

6. Press **Open pull request**. The dialog lists every saved paper file that differs from
   `main`; tick the ones that belong together. They are committed on top of `main` in a
   separate worktree (your checkout is untouched, and no local branch is made), pushed as a
   branch `add/...`, and the PR is opened with the GitHub CLI (`gh`) if it is installed, or in
   your browser otherwise. Its description gets one line per paper with the theme, the
   sub-themes and why it is in scope; that last line is the model's, shown in the dialog for
   you to correct. Pressing it again for the same papers after a reviewer's comment adds a
   commit to the same pull request. In a clone of your fork, the pull request goes to the
   project. Or commit the changed files under `data/papers/` (plus any new thumbnail under
   `assets/thumbnails/`) yourself and open a pull request. **Do not commit `_site/`** &mdash;
   it is build output, ignored by git, and CI builds its own copy.

   The list marks a paper *in a pull request* once you have proposed it, and *behind main*
   when `main` has changed that paper since your checkout was last updated. A copy that is
   behind is never shared, because that would undo the newer change: run `git pull`, reload
   the editor and redo your edit. Sharing is also refused while you have unsaved changes,
   and a save is refused if the paper files changed on disk since the page loaded them (a
   `git pull` under the open editor); reload the page first.

   Maintainers also see **Commit to main & push** in that dialog; see
   [MAINTAINERS.md](MAINTAINERS.md#committing-straight-to-main-from-the-editor).

#### Bulk smart import

Smart import takes one link. Bulk smart import takes a request and comes back with a batch:

1. **Plan.** The model turns your words into six to eight short search queries (one per
   sub-theme at least, if you picked more than eight and wrote no request). The publication
   window is the one you choose under *Published*, or the one in your request (&ldquo;since
   March 2026&rdquo;, &ldquo;past year&rdquo;, &ldquo;before 2024&rdquo;, &ldquo;since the
   survey&rdquo;), or the last twelve months. A year that is plainly the subject (&ldquo;1970s
   housing&rdquo;) is left in the topic. You can also write the queries yourself.
2. **Search.** arXiv, Crossref and OpenAlex are asked for work published in that window.
   These are scholarly indexes, not the open web, because a title, an author list or an
   abstract may only come from the paper or a registry. A window that ends today has no
   upper bound: journals date online-first articles to a later issue.
3. **Merge.** The same paper found in several indexes becomes one candidate (a preprint
   that has since been published gets the journal's DOI and venue), and everything already
   in the database (same DOI, arXiv id, title or URL) is dropped.
4. **Screen.** Best matches first, the model is asked two things about each abstract. First,
   is the paper about what you asked for? (Only when you wrote a request.) Then, for those
   that are: theme, sub-themes, type and tags, with a verdict against [SCOPE.md](SCOPE.md).
   It stops when as many papers fit as you asked for.

The results arrive in groups: *fits your request* (ticked), *not classified* (no abstract
in the indexes, or no model), *in scope but under other sub-themes*, *judged out of scope*,
and *set aside: not about your request*. The model can be wrong in either direction, so
the last three stay visible and can still be ticked. **Add selected to the review queue**
puts the chosen ones into the editor with their classification filled in.

Nothing is in the database yet. Each queued paper shows where every fact came from, the
model's reasoning and a link to the paper. Check it, correct what is wrong, and press
**Checked, next**, or **Discard**. **Save Database** writes only the papers you have
verified (rendering the cover of each from its PDF) and keeps the rest waiting, so a long
queue can be worked through in sittings (the queue lives in the browser tab: a reload loses
the unverified ones, though the search results can be opened again from *Bulk smart
import*).

Without a model the search still runs, with built-in queries for each sub-theme and a
keyword screen, and you classify the results yourself. OpenAlex answers without a key from
a small shared daily budget; `export OPENALEX_API_KEY=...` (free at openalex.org) gives you
your own. Crossref's public pool allows one search a second, so a run takes a minute or
two. arXiv's API blocks an address that asks too much for about a day; the run then says
so and carries on with the other two.

Every finished search is kept in `.xrai/bulk/` (git-ignored), so its results survive a
restart; the *Results* picker at the top of the list reopens earlier ones.

**Candidates prepared elsewhere** (a literature survey, an agent's list, a colleague's
files) go through the same review. Put them in a folder as `<id>.yaml` entry files and run

```bash
python xrai.py queue path/to/papers path/to/borderline \
    --title "Survey, Dec 2026" --verdicts "path/to/verdicts/*.jsonl" --index path/to/SURVEY.md
```

`--verdicts` (JSON lines of `{id, verdict, reason}`) and `--index` (venues and citation
counts) are optional. A folder named `borderline` lands in its own group. Nothing is ticked
in such a list: filter by theme or words, tick a manageable batch, add it to the review
queue, verify, save, and repeat. Papers already in the database are left out, and ones you
have saved show as such the next time you open the list.

The same search from the command line, which writes nothing:

```bash
python xrai.py discover "scan-to-BIM with language models, last 6 months" \
    --subtheme "Floorplan Reconstruction and Parameterization" --max 10
```

> **Note on the BibTeX field.** Every paper needs one, and the editor shows a small
> badge next to the field telling you whether the entry is well-formed and whether its
> citation key matches the paper id. Leaving it empty is fine: it gets resolved on save.

---

### Method 2: Adding a File by Hand (or with an AI Agent)

For a paper on arXiv or with a DOI, let the tooling draft the file with verified facts:

```bash
python xrai.py check-duplicate 10.1016/j.autcon.2023.104745   # already in? (exit 3 if so)
python xrai.py add 10.1016/j.autcon.2023.104745               # writes data/papers/<id>.yaml
```

`add` says where the facts came from and where the abstract came from. The facts come from arXiv
or Crossref. When arXiv refuses your address, which it does for about a day after too many
requests, Semantic Scholar stands in. Crossref has no abstract for many publishers, so a
missing abstract is looked up in OpenAlex, then Semantic Scholar, then Elsevier. If none of
them has it, copy it from the paper; never write one.

#### Registry API keys (all optional)

Everything works without keys, but slower and with gaps. Put the ones you have in your
shell profile (`~/.zshrc` or `~/.bashrc`), then open a new terminal or restart your editor:

```bash
export OPENALEX_API_KEY=...    # free at https://openalex.org/settings/api; without it, a small shared daily budget
export S2_API_KEY=...          # free on request at https://www.semanticscholar.org/product/api (1 request/second)
export ELSEVIER_API_KEY=...    # free at https://dev.elsevier.com; returns abstracts only on a subscribing
                               #   network (a university network or VPN)
export XRAI_CONTACT_EMAIL=...  # optional: sent to Crossref and OpenAlex for their faster "polite" pools
```

Requests to each registry are spaced out and retried when it says it is busy (HTTP 429 or
503), so a key mostly buys you a budget of your own. The same lookups run in the web editor's
Smart import, in bulk import, and in the MCP server's `draft_entry` tool. The language model
has its own settings (`XRAI_LLM_*`, see Method 1).

Then fill in the classification (`primary_category`, `subthemes`, `tags`, `type`; see
`python xrai.py taxonomy`). Otherwise create `data/papers/<id>.yaml` yourself. The file holds a
single paper:

```yaml
id: eastman2011bim
title: 'BIM Handbook: A Guide to Building Information Modeling'
authors: Charles M. Eastman, Paul Teicholz, Rafael Sacks
year: '2011'
primary_category: Computational BIM and Intelligent Operations
subthemes:
- Quality Control and Validation
type: review
tags:
- BIM
- Quality Control and Validation
abstract: Building Information Modeling (BIM) offers a novel approach to design,
  construction, and facility management...
paper: https://books.google.com/books?id=-GjrBgAAQBAJ
```

Then let the tooling fill in the citation and check your work:

```bash
python src/bibtex_sync.py     # adds the bibtex field
python build.py --check       # the checks CI runs; its messages say what to fix
```

The exact shape of an entry is described by a JSON Schema,
[`schema/paper.schema.json`](schema/paper.schema.json), which editors and LLM tools can
use directly. If you ask an AI agent to add a paper, point it at [`AGENTS.md`](AGENTS.md) (Claude Code
picks it up automatically, along with the `add-paper` skill and the repository's MCP server),
and have it run `python build.py --check` before you review the result. What belongs in the
database is set out in [`SCOPE.md`](SCOPE.md). You are responsible for what you submit: check the title, authors,
link and classification yourself.

The web editor also has a **Download paper file** button that produces this file from the
form, for when you would rather not run anything locally.

### Required Fields

- `id`: The first author's surname, the year, and the first word of the title, in
  lowercase ASCII letters and digits (e.g. `kerbl20233d`, `muller2022instant`). It is the
  file name, the BibTeX citation key and the paper's page URL, so it must be unique. If
  two papers would get the same id, add `2` to the second.
- `title`: Complete paper title.
- `authors`: Comma-separated, each written `Given Family`.
- `year`: Publication year, as a quoted string.
- `paper`: Direct URL to the paper's PDF, publisher page, or abstract page.
- `primary_category`: The theme (must match one of the six below exactly).
- `subthemes`: One or more of the survey's fifteen sub-themes (sections 2.1&ndash;7.3,
  listed in [`src/taxonomy.py`](src/taxonomy.py)). They may lie outside the paper's own
  theme. If you leave this out, `python build.py` fills it in from the tags; check the
  result.
- `type`: `research`, `review`, `dataset`, `tool` or `case-study`. Also filled in from
  the tags if missing (a paper tagged both *Review Paper* and *Case Study* is a review).
- `abstract`: The paper's abstract, or a brief description of its contribution.
- `tags`: At least one tag, from the taxonomy in
  [`src/taxonomy.py`](src/taxonomy.py). CI rejects anything else, so the filters do
  not fragment. The editor's tag picker is built from that same file, so whatever it
  offers is always valid. To introduce a genuinely new tag, add it to the relevant
  group in `src/taxonomy.py` in the same pull request &mdash; that single file also drives
  the site's tag ordering, the highlight styling and the category dropdown.
- `bibtex`: The citation. **You do not write this by hand** &mdash; see below.

### Optional Fields

- `doi`: The bare DOI (`10.1145/3592433`, not a URL).
- `arxiv_id`: The arXiv identifier without a version (`2308.04079`).
- `project_page`: Link to the project or research page.
- `code`: Link to the source repository.
- `video`: Link to a video.
- `thumbnail`: Path under `assets/thumbnails/`. Papers without one get a placeholder.
- `publication_date`: Full date (`YYYY-MM-DD`), used for sorting where available.
- `in_survey`: `true` if the paper is cited in v1 of the survey (May 2026). Leave it out
  for new papers.
- `aliases`: Former ids of this paper. Only needed when an id changes: the site keeps a
  redirect from each old page to the current one.

Leave out any optional field you have no value for. `doi` and `arxiv_id` are how
duplicates are caught, so please include them when they exist.

### BibTeX (required, and generated for you)

Every entry carries a `bibtex` field, which powers the 📚 BibTeX button and the
"Download .bib" export. After adding a paper, run:

```bash
python src/bibtex_sync.py
```

It fills in any missing entries by working through, in order:

1. **`main.bib`** &mdash; the survey paper's bibliography, matched by citation key, DOI,
   then title. This covers most papers.
2. **arXiv** &mdash; for papers with an `arxiv_id` or an arXiv link.
3. **DOI content negotiation** &mdash; for papers with a resolvable DOI.
4. **A generated `@misc`** &mdash; built from the entry's fields, for web resources
   (standards bodies, project pages, articles) that have no DOI or arXiv record.

The last step always succeeds, so no paper is left without a citation. The script
rewrites every citation key to match the paper's `id`. Useful flags:

```bash
python src/bibtex_sync.py --dry-run     # report what it would resolve, write nothing
python src/bibtex_sync.py --check       # fail if any paper lacks a bibtex entry
python src/bibtex_sync.py --refresh     # re-resolve entries that already have one
python src/bibtex_sync.py --offline     # skip arXiv/DOI lookups, use main.bib only
```

Fuzzy title matches are printed with a confidence score so you can eyeball them.
If a paper resolves to the wrong reference, add or correct its entry in `main.bib`
and re-run with `--refresh`.

Lookups identify themselves with a generic client name. If you want doi.org to have a
contact address for you (it gives such clients a steadier service), set it yourself:
`export XRAI_CONTACT_EMAIL=you@example.org`.

### Paper Categories

`primary_category` must be exactly one of the six themes of the
[survey paper](https://doi.org/10.5281/zenodo.20283895):

- `AI-Driven Design and Generative Architecture`
- `Reality Capture and Digital Twins`
- `Computational BIM and Intelligent Operations`
- `Heritage Conservation and Cultural Preservation`
- `Sustainability and Environmental Performance`
- `Human-Computer Interaction and Human-Building Interaction`

Real estate valuation is a sub-theme of the last one, as in the paper: give such papers
the `Human-Computer Interaction and Human-Building Interaction` category, the
`Experience-Centered Sustainable Real Estate Valuation and Economics` sub-theme and the
`AI-Powered Real Estate Valuation` tag.

**Theme, sub-themes and tags, in short:** the theme is the one place a paper is filed;
sub-themes say which parts of the survey it speaks to (often more than one); tags are
the fine-grained vocabulary for filtering.

## 🔧 Testing Your Changes

Before submitting a PR, please test your changes:

1. **Build everything:**

   ```bash
   python build.py
   ```

   That resolves missing BibTeX entries, validates the database, refreshes the JSON
   schema, converts new thumbnails to WebP and builds the site into `_site/`. It stops
   at the first failure and tells you what to fix.

   Useful flags:

   ```bash
   python build.py --check        # validate only, change nothing (what CI gates on)
   python build.py --serve        # build, then open it at http://127.0.0.1:8000
   python build.py --offline      # skip arXiv/DOI lookups
   ```

2. **Run the tests** (needed only if you changed code under `src/`):

   ```bash
   pip install -r requirements-dev.txt
   python -m pytest
   ```

3. **Check it in a real browser** (recommended for changes to the site). This loads the
   generated pages in Chrome and fails on any broken request, console error, or
   regression in the filters, dropdowns and BibTeX dialog:

   ```bash
   pip install playwright
   python src/dev/verify_site.py _site
   ```

4. **Check your links** (optional; needs network). CI runs this on the entries a pull
   request changes and shows the result to the reviewer:

   ```bash
   python src/validate_yaml.py --urls
   ```

## 🗂️ How the repository fits together

| Path | What it is |
|---|---|
| `data/papers/<id>.yaml` | **The database.** One file per paper. Everything else is generated from these. |
| `schema/paper.schema.json` | JSON Schema of a paper file. Generated by `src/schema.py`; never edited. |
| `main.bib` | Bibliography for the survey paper; the primary source for citations. |
| `src/taxonomy.py` | **Single source of truth** for tags and categories &mdash; drives the site's tag order, the editor's picker, the highlight styling, the schema and validation. |
| `src/database.py` | Reads and writes the paper files. Everything that touches the data goes through it. |
| `build.py` | One-command build (resolve &rarr; fill sub-themes/type &rarr; validate &rarr; schema &rarr; optimize &rarr; generate). |
| `src/fill_derived.py` | Fills missing `subthemes` and `type` from the tags; never overwrites a value. |
| `src/generate.py` | Site generator: index, `papers/`, analytics, sitemap, 404, `papers.json`, `stats.json`, redirects for former ids. |
| `src/bibtex_sync.py` | Resolves citations from `main.bib`, arXiv, DOI, or a generated `@misc`. |
| `src/validate_yaml.py` | The checks CI runs. Offline by default; `--urls` adds link checks. |
| `src/optimize_images.py` | JPEG/PNG &rarr; WebP for thumbnails. |
| `src/web_editor_server.py` + `src/templates/editor.html` | The web editor. |
| `tests/` | Unit and build tests (`python -m pytest`). |
| `xrai.py`, `src/query.py`, `src/metadata.py` | Command line: search, duplicates, drafting and checking entries. |
| `src/mcp_server.py`, `.mcp.json` | The same operations as an MCP server for AI agents. |
| `src/ingest.py`, `src/classify.py`, `src/llm.py` | Smart import: facts with provenance, LLM classification suggestions. |
| `src/bulk_import.py` | Bulk smart import: plan queries, search arXiv/Crossref/OpenAlex, merge, screen. |
| `src/propose.py` | Branch, commit, push and PR for saved papers (the editor's *Open pull request*); direct commit to `main` for maintainers. |
| `src/pages.py` | Theme pages, "since the survey", the Atom feed, related papers, the heatmap. |
| `src/maintenance.py` | Weekly reports: dead links, published preprints, new candidates. |
| `MAINTAINERS.md` | How PRs, issues and releases are handled. |
| `AGENTS.md`, `SCOPE.md`, `.claude/skills/` | Instructions for AI agents (and a scope rubric for everyone). |
| `src/dev/verify_site.py`, `src/dev/verify_editor.py` | Browser checks of the site and of the editor (Playwright). Dev-only; not shipped. |
| `_site/` | **Build output.** Not committed; CI builds and deploys its own copy. |

The website is deployed by GitHub Actions straight from a fresh build. Nothing generated
is stored in the repository: edit the sources under `data/` and `src/`, never the output.

### How pull requests are reviewed

CI classifies each pull request and says so in its summary:

- **Data only** &mdash; it touches nothing but `data/papers/*.yaml` and
  `assets/thumbnails/*`. Once the checks are green these can be merged in batches with a
  single approval.
- **Anything else** &mdash; code, workflows, the taxonomy, documentation. These get a full
  review.

## 📋 Pull Request Guidelines

### PR Requirements

- **Clear description** of what you're adding/changing
- **Working links** to papers and resources
- **Appropriate categorization** and tags
- **Proper formatting** following existing style
- **One topic per PR** (don't mix unrelated changes)
- **If an AI tool helped**, say so in the description, and confirm you checked the entries yourself

## 🚫 What NOT to Include

Please don't add:

- Papers not related to XR/AI in Architecture
- Broken or inaccessible links
- Duplicate entries
- Incomplete information (missing abstracts, authors, etc.)
- Generated files (`_site/`, `index.html`, `papers/*.html`, ...) &mdash; CI rejects a PR that commits them
- Personal projects without peer review (unless in appropriate section)

## 🛠️ Adding Other Resources

For non-paper resources (tools, datasets, tutorials):

1. **Fork and create a branch**
2. **Edit the appropriate section** in README.md
3. **Follow existing formatting**
4. **Create a Pull Request**

## 🆘 Need Help?

- **Check existing issues** on GitHub
- **Look at recent PRs** for examples
- **Create an issue** if you're unsure about something
- **Ask questions** in your PR description

---

## ⚖️ Code of Conduct

By contributing to this repository, you agree to:

- Provide accurate and verifiable information
- Respect intellectual property rights
- Follow the contribution guidelines
- Be respectful in all interactions
- Wait for approval before merging changes

Thank you for helping make this resource better for the XRAI Architecture community! 🏗️✨
