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

We use a custom database editor to maintain the paper database. To add or edit papers:

### Method 1: Using the Web-Based Editor (Recommended)

This runs a local web application that allows you to easily manage papers from any browser, with no display server or external GUI dependencies required.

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
   - Add new papers manually (with instant form validation and tag selector buttons).
   - Fetch metadata automatically using the **arXiv Details Fetcher** (just input any arXiv URL or ID).
   - Edit, delete, or filter existing entries.
   - Leave the **BibTeX** field blank if you don't have the citation to hand &mdash; see below.

5. Click **Save Database**. That runs the whole publish pipeline for you:

   1. writes the YAML,
   2. resolves any missing **BibTeX** entries (`src/bibtex_sync.py`),
   3. validates the database the same way CI does (`src/validate_yaml.py --structure-only`),
   4. converts new thumbnails to WebP (`src/optimize_images.py`),
   5. regenerates the site &mdash; `index.html`, the per-paper pages under `papers/`,
      `analytics.html`, `sitemap.xml`, `404.html` and `assets/bibtex.json`,
   6. regenerates `README.md`.

   If validation fails, the editor says so instead of reporting success, and the
   terminal prints exactly which entries are wrong. Fix them and save again.

> **Note on the BibTeX field.** Every paper needs one, and the editor shows a small
> badge next to the field telling you whether the entry is well-formed and whether its
> citation key matches the paper id. Leaving it empty is fine: it gets resolved on save.
> Only the **Download YAML** button (static mode) skips that step, because it has no
> backend to run &mdash; run `python src/bibtex_sync.py` yourself after saving that file.

---

### Method 2: Using the Desktop App (Alternative)

If you prefer a traditional desktop GUI, you can launch the PyQt6-based application. Note that this requires a local display server.

1. Install dependencies:

    ```bash
    pip install -r requirements.txt
    ```

2. Install Poppler (required for PDF thumbnail processing inside the desktop client):
    - **Ubuntu/Debian:**

      ```bash
      sudo apt-get install poppler-utils
      ```

    - **macOS:**

      ```bash
      brew install poppler
      ```

    - **Windows:**
      - Download and install from: <https://github.com/oschwartz10612/poppler-windows/releases/>
      - Add the `bin` directory to your system PATH

3. Run the desktop editor:

    ```bash
    python editor.py --desktop
    ```

The desktop editor writes the YAML but, unlike the web editor, does not run the rest of
the pipeline. After saving, finish up with one command:

```bash
python build.py
```

---

### Method 3: Manual YAML Editing

If you prefer to edit the YAML file directly, add your paper entry to `awesome_xrai_architecture_papers.yaml` using the following format:

```yaml
- id: charles2011bim
  title: 'BIM Handbook: A Guide to Building Information Modeling'
  authors: Charles M. Eastman, Paul Teicholz, Rafael Sacks
  year: '2011'
  primary_category: Reality Capture and Digital Twins
  abstract: Building Information Modeling (BIM) offers a novel approach to design,
    construction, and facility management...
  paper: https://books.google.com/books?id=-GjrBgAAQBAJ
  project_page: ''
  code: ''
  video: ''
  tags:
  - 3D Reconstruction
  - BIM
  - Quality Control and Validation
  thumbnail: assets/thumbnails/charles2011bim.jpg
  bibtex: |-
    @book{charles2011bim,
      title = {BIM Handbook: A Guide to Building Information Modeling},
      author = {Charles M. Eastman and Paul Teicholz and Rafael Sacks},
      year = {2011},
      publisher = {John Wiley \& Sons}
    }
```

### Required Fields

- `id`: A unique ID (usually `firstauthorYEARshorttitle`, e.g. `charles2011bim`). It is
  also the BibTeX citation key and the paper's anchor on the site, so it must be unique.
- `title`: Complete paper title.
- `authors`: Comma-separated author string (a YAML list also works).
- `year`: Publication year, as a quoted string.
- `paper`: Direct URL to the paper's PDF, publisher page, or abstract page.
- `primary_category`: The main category (must match one of the categories below exactly).
- `abstract`: Brief description of the paper and its contributions.
- `tags`: At least one tag, from the taxonomy in
  [`src/taxonomy.py`](src/taxonomy.py). CI rejects anything else, so the filters do
  not fragment. The editor's tag picker is built from that same file, so whatever it
  offers is always valid. To introduce a genuinely new tag, add it to the relevant
  group in `src/taxonomy.py` — that single file also drives the site's tag ordering,
  the highlight styling and the category dropdown.
- `bibtex`: The citation. **You do not write this by hand** — see below.

### Optional Fields

- `project_page`: Link to the project or research page.
- `code`: Link to the source repository.
- `video`: Link to a video.
- `thumbnail`: Path under `assets/thumbnails/`. Papers without one get a placeholder.
- `publication_date`: Full date (`YYYY-MM-DD`), used for sorting where available.

### BibTeX (required, and generated for you)

Every entry carries a `bibtex` field, which powers the 📚 BibTeX button and the
"Download .bib" export. After adding a paper, run:

```bash
python src/bibtex_sync.py
```

It fills in any missing entries by working through, in order:

1. **`main.bib`** — the survey paper's bibliography, matched by citation key, DOI,
   then title. This covers most papers.
2. **arXiv** — for papers whose `paper` URL is an arXiv link.
3. **DOI content negotiation** — for papers with a resolvable DOI.
4. **A generated `@misc`** — built from the YAML fields, for web resources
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

### Paper Categories

To maintain organization, the `primary_category` field must match one of the following exactly:

- `AI-Driven Design and Generative Architecture`
- `Reality Capture and Digital Twins`
- `Computational BIM and Intelligent Operations`
- `Heritage Conservation and Cultural Preservation`
- `Sustainability and Environmental Performance`
- `Sustainable Real Estate Valuation and Economics`
- `Human-Computer Interaction and Human-Building Interaction`

## 🔧 Testing Your Changes

Before submitting a PR, please test your changes:

1. **Build everything:**

   ```bash
   python build.py
   ```

   That resolves missing BibTeX entries, validates the database, converts new
   thumbnails to WebP, regenerates the site (`index.html`, `papers/`,
   `analytics.html`, `sitemap.xml`, `404.html`, `assets/bibtex.json`) and
   rebuilds `README.md`. It stops at the first failure and tells you what to fix.

   Useful flags:

   ```bash
   python build.py --check        # validate only, change nothing (what CI gates on)
   python build.py --serve        # build, then open it at http://127.0.0.1:8000
   python build.py --offline      # skip arXiv/DOI lookups
   ```

2. **Check it in a real browser** (recommended). This loads the generated pages
   in Chrome and fails on any broken request, console error, or regression in
   the filters, dropdowns and BibTeX dialog:

   ```bash
   pip install playwright
   python src/dev/verify_site.py _site
   ```

## 🗂️ How the repository fits together

| Path | What it is |
|---|---|
| `awesome_xrai_architecture_papers.yaml` | The database. Everything else is generated from it. |
| `main.bib` | Bibliography for the survey paper; the primary source for citations. |
| `src/taxonomy.py` | **Single source of truth** for tags and categories — drives the site's tag order, the editor's picker, the highlight styling and validation. |
| `build.py` | One-command build (resolve → validate → optimize → generate → README). |
| `src/generate.py` | Site generator: index, `papers/`, analytics, sitemap, 404, `assets/bibtex.json`. |
| `src/bibtex_sync.py` | Resolves citations from `main.bib`, arXiv, DOI, or a generated `@misc`. |
| `src/validate_yaml.py` | The checks CI runs. `--structure-only` is offline. |
| `src/optimize_images.py` | JPEG/PNG → WebP for thumbnails. |
| `src/web_editor_server.py` + `src/templates/editor.html` | The web editor. |
| `src/yaml_editor.py` | The PyQt6 desktop editor. |
| `src/dev/verify_site.py` | Browser checks (Playwright). Dev-only; not shipped. |
| `index.html`, `papers/`, `analytics.html`, … | **Generated.** Never edit by hand. |

Generated files are committed so GitHub Pages can serve them, but the deploy workflow
regenerates and re-commits them anyway. Edit the sources under `src/`, never the output.

## 📋 Pull Request Guidelines

### PR Requirements

- **Clear description** of what you're adding/changing
- **Working links** to papers and resources
- **Appropriate categorization** and tags
- **Proper formatting** following existing style
- **One topic per PR** (don't mix unrelated changes)

## 🚫 What NOT to Include

Please don't add:

- Papers not related to XR/AI in Architecture
- Broken or inaccessible links
- Duplicate entries
- Incomplete information (missing abstracts, authors, etc.)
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
