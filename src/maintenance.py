#!/usr/bin/env python3
"""Periodic upkeep reports, as Markdown on stdout.

    python src/maintenance.py links         # entries whose links no longer answer
    python src/maintenance.py preprints     # arXiv-only entries that have since gained a DOI
    python src/maintenance.py discover      # recent arXiv papers that look in scope and are not in yet
        [--days 14] [--max 40]

The weekly workflow (.github/workflows/maintenance.yml) posts each report to a
pinned issue. Nothing here edits the database: each finding is for a person
(or an agent they direct) to act on in an ordinary pull request.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from database import URL_FIELDS, load_papers, normalize_title  # noqa: E402

# Built from the survey's search strategy (Appendix A.6), which required a
# building/space term AND a technology term. arXiv's query parser is unreliable
# with nested boolean expressions, so each query is one plain phrase and the
# AND is applied here, to the abstract.
DISCOVERY_PHRASES = [
    "building information modeling", "scan-to-BIM", "floor plan", "floorplan", "digital twin",
    "indoor scene", "architectural design", "generative design", "cultural heritage", "built environment",
    "construction site", "building energy", "smart building", "occupant behavior", "property valuation",
    "real estate valuation",
]
BUILDING_TERMS = re.compile(
    r"\b(buildings?|BIM|floor ?plans?|architectur\w*|construction|indoor|rooms?|interior|heritage|"
    r"built environment|facilit(?:y|ies) management|real estate|HVAC|occupan\w+|urban design)\b", re.I)
TECH_TERMS = re.compile(
    r"\b(virtual reality|augmented reality|mixed reality|extended reality|VR|XR|deep learning|"
    r"machine learning|neural|diffusion|transformer|language models?|LLMs?|VLMs?|vision-language|"
    r"Gaussian splatting|NeRF|point clouds?|reconstruction|segmentation|generative|reinforcement learning|"
    r"artificial intelligence|computer vision|digital twins?|immersive|metaverse|deep[- ]learning|"
    r"machine[- ]learning|transfer learning|data-driven|knowledge graphs?|object detection|foundation models?|"
    r"predict(?:ion|ive|ing)|forecasting|recognition)\b",
    re.I)


# The acronyms are matched as written: "AR" is augmented reality, "ar" is not,
# and a case-blind "MR" would match "Mr".
TECH_ACRONYMS = re.compile(r"\b(AI|AR|MR|ML|DL|CNNs?|GANs?|BERT|GPT|IoT|LiDAR|SLAM|HBIM)\b")


def looks_in_scope(title: str, abstract: str) -> bool:
    text = f"{title} {abstract}"
    return bool(BUILDING_TERMS.search(text) and (TECH_TERMS.search(text) or TECH_ACRONYMS.search(text)))


def report_links(papers) -> str:
    from validate_yaml import validate_urls
    errors = validate_urls(papers)
    if not errors:
        return f"All links of {len(papers)} entries answered on {datetime.now():%Y-%m-%d}.\n"
    lines = [f"{len(errors)} link(s) did not answer on {datetime.now():%Y-%m-%d}. Publishers sometimes block "
             f"automated checks, so open each one before changing anything.", ""]
    lines += [f"- [ ] {e}" for e in errors]
    return "\n".join(lines) + "\n"


def report_preprints(papers) -> str:
    import arxiv
    pending = [p for p in papers if p.get("arxiv_id") and not p.get("doi")]
    found = []
    client = arxiv.Client(page_size=50, delay_seconds=3)
    for i in range(0, len(pending), 50):
        batch = {p["arxiv_id"]: p for p in pending[i:i + 50]}
        for r in client.results(arxiv.Search(id_list=list(batch), max_results=len(batch))):
            aid = r.get_short_id().split("v")[0]
            if r.doi and aid in batch and not r.doi.lower().startswith("10.48550/"):
                found.append((batch[aid], r.doi, r.journal_ref))
    if not found:
        return f"None of the {len(pending)} arXiv-only entries has a published version recorded on arXiv yet.\n"
    lines = [f"{len(found)} preprint(s) now have a published version. Add the `doi` (and update `paper` "
             f"and `year` if they changed), then run `python src/bibtex_sync.py --refresh`.", ""]
    lines += [f"- [ ] `{p['id']}`: https://doi.org/{doi}" + (f" ({ref})" if ref else "") for p, doi, ref in found]
    return "\n".join(lines) + "\n"


def report_discover(papers, days: int, limit: int) -> str:
    import arxiv
    known_ids = {p.get("arxiv_id") for p in papers}
    known_titles = {normalize_title(p.get("title")) for p in papers}
    since = datetime.now(timezone.utc) - timedelta(days=days)
    client = arxiv.Client(page_size=100, delay_seconds=3)
    seen, rows = set(), []
    for phrase in DISCOVERY_PHRASES:
        search = arxiv.Search(query=f'abs:"{phrase}"', max_results=100,
                              sort_by=arxiv.SortCriterion.SubmittedDate)
        for r in client.results(search):
            if r.published < since:
                break
            aid = r.get_short_id().split("v")[0]
            if aid in seen or aid in known_ids or normalize_title(r.title) in known_titles:
                continue
            if phrase.lower() not in f"{r.title} {r.summary}".lower() or not looks_in_scope(r.title, r.summary):
                continue
            seen.add(aid)
            rows.append(r)
        time.sleep(3)
    rows.sort(key=lambda r: r.published, reverse=True)
    if not rows:
        return f"No new candidates in the last {days} days.\n"
    lines = [f"{len(rows)} recent arXiv paper(s) matched the survey's search terms and are not in the database "
             f"(showing {min(limit, len(rows))}). These are **candidates**, not recommendations: check each "
             f"against SCOPE.md. To add one: `python xrai.py add <id>`, or use Smart import in the editor.", ""]
    for r in rows[:limit]:
        aid = r.get_short_id().split("v")[0]
        lines.append(f"- [ ] [{' '.join(r.title.split())}](https://arxiv.org/abs/{aid}) "
                     f"({r.published:%Y-%m-%d}, `{aid}`)")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("report", choices=["links", "preprints", "discover"])
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--max", type=int, default=40)
    args = ap.parse_args()
    papers = load_papers(fill_defaults=False)
    if args.report == "links":
        print(report_links([p for p in papers if any(p.get(f) for f in URL_FIELDS)]))
    elif args.report == "preprints":
        print(report_preprints(papers))
    else:
        print(report_discover(papers, args.days, args.max))
    return 0


if __name__ == "__main__":
    sys.exit(main())
