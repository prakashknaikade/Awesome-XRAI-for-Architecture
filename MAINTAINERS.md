# Maintaining XRAI4AEC

How pull requests, issues and upkeep are handled, so that a growing number of contributions,
many of them prepared by AI agents, stays quick to review.

## Pull requests

Every PR is labelled by path (`.github/labeler.yml`) and validated (`validate-pr.yml`). The job
summary states whether it is data-only.

| Label | Meaning | Review |
|---|---|---|
| `data-only` | Only `data/papers/*.yaml` and `assets/thumbnails/*` changed | One approval, can be batch-merged |
| `taxonomy` | `src/taxonomy.py` or the schema changed | Full review; it changes what every entry may say |
| `code`, `workflows` | Anything that runs | Full review; never merge unread |
| `docs` | Markdown and agent skills | Light review |

### Data-only PRs: batch merge

Once a week, or whenever several are waiting:

```bash
gh pr list --label data-only --state open --json number,title,statusCheckRollup \
  --jq '.[] | select(all(.statusCheckRollup[]; .conclusion == "SUCCESS")) | "\(.number)\t\(.title)"'

# for each one: look it over (or use the review-paper-pr skill), then
gh pr checkout <n> && python xrai.py review origin/main --suggest
gh pr review <n> --approve && gh pr merge <n> --squash --delete-branch
```

`xrai.py review` runs every check on the changed entries. With `--suggest` it also asks the
local model for a second opinion on scope and classification, and prints only where it
disagrees. The facts (title, authors, year, links) still need a glance at the source. The
`review-paper-pr` skill (`.claude/skills/`) walks an agent through the same procedure and
produces a merge/changes/close recommendation per entry.

Since each paper is its own file, data-only PRs only conflict when they add the same paper.
`validate-pr` rejects duplicates by DOI, arXiv id, title and URL.

### What to push back on

- Facts that do not match the source. Ask for the registry value.
- Padding: long tag lists, or a sub-theme for every passing mention.
- Out of scope per `SCOPE.md`. Close with a pointer to the clause.
- Generated files (`_site/`, `index.html`, `papers/*.html`). CI fails these already.
- No AI disclosure when the PR plainly came from an agent. Ask; do not assume bad faith.

## Issues

- **Suggest a paper** (issue form): `suggestion-reply.yml` replies with the draft entry (facts
  only) or the existing duplicate. Turn a good one into a PR with
  `python xrai.py add <id>` or the editor's Smart import, then close the issue from the PR.
- **Maintenance** (label `maintenance`): `maintenance.yml` keeps three standing issues current
  every Monday:
  - *links that no longer answer*
  - *preprints that have been published*: add `doi`, update `paper`/`year`, then
    `python src/bibtex_sync.py --refresh`
  - *new papers to consider*: arXiv papers matching the survey's search terms. These are
    candidates, not recommendations.

## Releases

Tag a release when the database has grown meaningfully (say, every quarter), so that a
specific state can be cited. See "Citing a version" in the README. If the repository is
connected to Zenodo, each GitHub release receives its own DOI; `.zenodo.json` holds the
metadata.

## Changing the taxonomy

The taxonomy mirrors the survey. Change it deliberately, in its own PR:

1. Edit `src/taxonomy.py`.
2. Run `python src/schema.py`.
3. Update every affected entry in the same PR.
4. Note the change in the PR description, since it may matter for the next version of the paper.
