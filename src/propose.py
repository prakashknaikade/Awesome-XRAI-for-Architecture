#!/usr/bin/env python3
"""Put one or more paper files on a fresh branch and open a pull request.

    python src/propose.py <id> [<id> ...] [--no-push]

Works in a temporary git worktree based on origin/main, so the current
checkout -- its branch, staged and unstaged changes -- is never touched. Only
data/papers/<id>.yaml and that paper's thumbnails are copied across. The
branch is pushed and, if the GitHub CLI (`gh`) is installed and signed in, a
pull request is opened; otherwise the URL for opening one by hand is returned.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from database import DATA_DIR, REPO_ROOT, load_papers  # noqa: E402


class ProposeError(Exception):
    pass


def git(*args, cwd=None, check=True) -> str:
    # Resolved per call, not bound at import time.
    result = subprocess.run(["git", *args], cwd=cwd or REPO_ROOT, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise ProposeError(f"git {' '.join(args)}: {(result.stderr or result.stdout).strip()}")
    return result.stdout.strip()


def repo_slug() -> str:
    url = git("remote", "get-url", "origin")
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?$", url)
    if not m:
        raise ProposeError(f"origin is not a GitHub repository: {url}")
    return m.group(1)


def propose(ids: list[str], *, push: bool = True, ai_assisted: bool = True) -> dict:
    papers = {p["id"]: p for p in load_papers(fill_defaults=False)}
    unknown = [i for i in ids if i not in papers]
    if unknown:
        raise ProposeError(f"no such paper(s): {unknown}. Save the database first.")

    branch = "add/" + ("-".join(ids) if len(ids) <= 2 else f"{ids[0]}-and-{len(ids) - 1}-more")
    git("fetch", "origin", "main", check=False)
    base = "origin/main" if git("rev-parse", "--verify", "-q", "origin/main", check=False) else "main"

    with tempfile.TemporaryDirectory(prefix="xrai-propose-") as tmp:
        work = Path(tmp) / "wt"
        git("worktree", "add", "-B", branch, str(work), base)
        try:
            for pid in ids:
                rel = (DATA_DIR / f"{pid}.yaml").relative_to(REPO_ROOT)
                (work / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(REPO_ROOT / rel, work / rel)
                git("add", str(rel), cwd=work)
                thumb = str(papers[pid].get("thumbnail") or "")
                for suffix in (Path(thumb).suffix, ".webp") if thumb else ():
                    src = (REPO_ROOT / thumb).with_suffix(suffix)
                    if src.is_file():
                        dst = work / src.relative_to(REPO_ROOT)
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, dst)
                        git("add", str(src.relative_to(REPO_ROOT)), cwd=work)

            if not git("diff", "--cached", "--name-only", cwd=work):
                raise ProposeError("these papers are already identical on main; nothing to propose")

            titles = [papers[i]["title"] for i in ids]
            subject = (f"Add {ids[0]}: {titles[0][:60]}" if len(ids) == 1 else f"Add {len(ids)} papers")
            body_lines = [f"- `{i}`: {papers[i]['title']} ({papers[i]['primary_category']}; "
                          f"{', '.join(papers[i].get('subthemes') or [])})" for i in ids]
            note = ("Prepared with the XRAI4AEC web editor. Facts were taken from registries where available; "
                    "the classification was suggested by a language model and checked by the contributor."
                    if ai_assisted else "Prepared with the XRAI4AEC web editor.")
            git("commit", "-m", subject + "\n\n" + "\n".join(body_lines), cwd=work)

            result = {"branch": branch, "files": git("show", "--name-only", "--format=", "HEAD", cwd=work).split("\n"),
                      "pushed": False, "pr_url": None}
            if not push:
                return result
            pushed = subprocess.run(["git", "push", "-u", "origin", f"HEAD:refs/heads/{branch}"],
                                    cwd=work, capture_output=True, text=True)
            if pushed.returncode != 0:
                result["error"] = ("Committed locally on branch " + branch + ", but the push failed: "
                                   + (pushed.stderr.strip().splitlines() or ["unknown error"])[-1]
                                   + ". Push it yourself with: git push -u origin " + branch)
                return result
            result["pushed"] = True
            slug = repo_slug()
            body = "## Papers\n\n" + "\n".join(body_lines) + "\n\n## AI assistance\n\n" + note + "\n"
            if shutil.which("gh"):
                pr = subprocess.run(["gh", "pr", "create", "--repo", slug, "--head", branch, "--base", "main",
                                     "--title", subject, "--body", body], cwd=work, capture_output=True, text=True)
                if pr.returncode == 0:
                    result["pr_url"] = pr.stdout.strip().splitlines()[-1]
                    return result
            result["compare_url"] = f"https://github.com/{slug}/compare/main...{branch}?expand=1"
            return result
        finally:
            git("worktree", "remove", "--force", str(work), check=False)


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 1
    try:
        result = propose(args, push="--no-push" not in sys.argv)
    except ProposeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for k, v in result.items():
        print(f"{k}: {v}")
    return 0 if not result.get("error") else 2


if __name__ == "__main__":
    sys.exit(main())
