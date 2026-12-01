#!/usr/bin/env python3
"""How well does a model reproduce the human classification?

    python src/dev/benchmark_classifier.py --models gemma4:latest qwen3.6:latest --n 40
    python src/dev/benchmark_classifier.py --n 0          # every entry (slow)

Each sampled entry is classified as if it were new (it is excluded from its own
few-shot examples) and compared with what people chose:

  theme      share of entries whose primary_category matches
  subthemes  mean Jaccard overlap of the sub-theme sets
  type       share of entries whose type matches
  tags       mean F1 of the tag sets
  scope      share judged in scope (every entry here was accepted by a person)

The sample is stratified by theme and fixed by --seed, so models are compared
on the same papers. Results go to stdout and, with --out, to a JSON file.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from classify import suggest  # noqa: E402
from database import load_papers  # noqa: E402
from llm import LLMError  # noqa: E402


def jaccard(a, b):
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 1.0


def f1(pred, gold):
    pred, gold = set(pred), set(gold)
    if not pred or not gold:
        return 0.0
    p, r = len(pred & gold) / len(pred), len(pred & gold) / len(gold)
    return 2 * p * r / (p + r) if p + r else 0.0


def sample(papers, n, seed):
    if n <= 0 or n >= len(papers):
        return list(papers)
    by_theme = defaultdict(list)
    for p in papers:
        by_theme[p["primary_category"]].append(p)
    rng = random.Random(seed)
    for group in by_theme.values():
        rng.shuffle(group)
    picked, i = [], 0
    while len(picked) < n:   # round-robin over themes
        for group in by_theme.values():
            if i < len(group) and len(picked) < n:
                picked.append(group[i])
        i += 1
    return picked


def run(model, entries, papers):
    rows = []
    for k, gold in enumerate(entries, 1):
        probe = {"id": gold["id"], "title": gold["title"], "abstract": gold["abstract"]}
        t0 = time.monotonic()
        try:
            got = suggest(probe, papers, model=model)
        except (LLMError, ValueError) as exc:
            print(f"  [{model}] {gold['id']}: {exc}", file=sys.stderr)
            continue
        rows.append({
            "id": gold["id"], "seconds": time.monotonic() - t0,
            "theme": got["primary_category"] == gold["primary_category"],
            "subthemes": jaccard(got["subthemes"], gold.get("subthemes") or []),
            "type": got["type"] == gold.get("type"),
            "tags": f1(got["tags"], gold["tags"]),
            "in_scope": got["in_scope"],
            "evidence_kept": len(got["evidence"]), "evidence_dropped": got["dropped_quotes"],
            "predicted_theme": got["primary_category"], "gold_theme": gold["primary_category"],
        })
        print(f"  [{model}] {k}/{len(entries)} {gold['id']}: theme {'ok' if rows[-1]['theme'] else 'MISS'} "
              f"({rows[-1]['seconds']:.0f}s)", file=sys.stderr, flush=True)
    return rows


def summarize(rows):
    n = len(rows) or 1
    mean = lambda key: sum(float(r[key]) for r in rows) / n  # noqa: E731
    kept = sum(r["evidence_kept"] for r in rows)
    total = kept + sum(r["evidence_dropped"] for r in rows)
    return {"papers": len(rows), "theme": mean("theme"), "subthemes": mean("subthemes"), "type": mean("type"),
            "tags_f1": mean("tags"), "in_scope": mean("in_scope"),
            "verbatim_quotes": kept / total if total else 0.0, "seconds_per_paper": mean("seconds")}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="+", default=["gemma4:latest"])
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out")
    args = ap.parse_args()

    papers = load_papers(fill_defaults=False)
    entries = sample(papers, args.n, args.seed)
    results = {}
    for model in args.models:
        rows = run(model, entries, papers)
        results[model] = {"summary": summarize(rows), "rows": rows}

    print(f"\n{'model':22s} {'n':>3s} {'theme':>6s} {'subth':>6s} {'type':>6s} {'tagF1':>6s} {'scope':>6s} "
          f"{'quotes':>6s} {'s/pap':>6s}")
    for model, r in results.items():
        s = r["summary"]
        print(f"{model:22s} {s['papers']:3d} {s['theme']:6.2f} {s['subthemes']:6.2f} {s['type']:6.2f} "
              f"{s['tags_f1']:6.2f} {s['in_scope']:6.2f} {s['verbatim_quotes']:6.2f} {s['seconds_per_paper']:6.1f}")
    if args.out:
        Path(args.out).write_text(json.dumps(results, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
