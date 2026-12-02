#!/usr/bin/env python3
"""Put one or more paper files on a fresh branch and open a pull request.

    python src/propose.py <id> [<id> ...] [--no-push]
    python src/propose.py <id> [<id> ...] --direct     # maintainers: commit to main and push
    python src/propose.py --list                       # paper files that differ from main

The commit is built in a temporary, detached git worktree on top of
origin/main, so the current checkout -- its branch, staged and unstaged
changes -- is not touched and no local branch is created. Only
data/papers/<id>.yaml and that paper's thumbnails are copied across. The
commit is pushed as branch add/<ids> and, if the GitHub CLI (`gh`) is
installed and signed in, a pull request is opened; otherwise the URL for
opening one by hand is returned. Proposing the same papers again adds a
commit to that branch, which updates the open pull request.

A file is never copied over a newer one: if main changed a paper (or its
thumbnail) after this checkout was last updated, and the copy here differs,
the proposal stops and says so instead of silently undoing that change.

--direct is for whoever may push to the project's main. The checkout is first
brought level with origin/main (a fast-forward, or nothing is done), the same
commit is built the same way, checked with `python build.py --check` (what CI
gates on) and pushed to main itself; GitHub refuses the push for everyone
else. Afterwards a checkout on main is fast-forwarded to it, so the files it
already holds become tracked instead of colliding with the next pull.
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from database import DATA_DIR, ID_RE, REPO_ROOT, load_papers  # noqa: E402

# Where pull requests go. A clone of a fork has the fork as `origin`; the
# project is then its `upstream` remote if there is one, else this.
PROJECT_SLUG = os.environ.get("XRAI_PROJECT_REPO", "prakashknaikade/Awesome-XRAI-for-Architecture")
THUMBNAIL_RE = re.compile(r"assets/thumbnails/[A-Za-z0-9][A-Za-z0-9._-]*")
# The last commit this checkout pushed to each add/... branch, so a branch
# somebody else has pushed to since is recognised and left alone.
PROPOSED_REFS = "refs/xrai/proposed"
FETCH_TIMEOUT, PUSH_TIMEOUT = 90, 240


class ProposeError(Exception):
    pass


def git(*args, cwd=None, check=True) -> str:
    # Resolved per call, not bound at import time.
    result = subprocess.run(["git", *args], cwd=cwd or REPO_ROOT, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise ProposeError(f"git {' '.join(args)}: {(result.stderr or result.stdout).strip()}")
    return result.stdout.strip()


def _remote(args: list[str], *, cwd=None, timeout: int) -> subprocess.CompletedProcess:
    """A git command that talks to the remote: never waits for a person, never waits for ever.

    A password prompt on the terminal the editor was started from would leave
    the browser with a spinner; so would a connection that stalls. Credential
    helpers and SSH agents still work.
    """
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    env.setdefault("GIT_SSH_COMMAND", "ssh -oBatchMode=yes -oConnectTimeout=20")
    cmd = ["git", "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=30", *args]
    proc = subprocess.Popen(cmd, cwd=cwd or REPO_ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            env=env, start_new_session=True)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:                        # git and whatever it started (ssh, a credential helper)
            os.killpg(proc.pid, signal.SIGKILL)
        except (OSError, AttributeError):
            proc.kill()
        proc.communicate()
        return subprocess.CompletedProcess(cmd, 124, "", f"fatal: no answer from the remote within {timeout} s")
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def _reason(text: str) -> str:
    """What git (or the build check) said went wrong, without colour codes or hint lines."""
    lines = [line.rstrip() for line in re.sub(r"\x1b\[[0-9;]*m", "", text or "").splitlines() if line.strip()]
    telling = [line for line in lines if line.lstrip().startswith(("error:", "fatal:", "remote:", "! ["))
               or line.startswith("\t")]
    return "\n".join(telling or lines[-6:]) or "no reason given"


def repo_slug(remote: str = "origin") -> str:
    url = git("remote", "get-url", remote)
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?/?$", url)
    if not m:
        raise ProposeError(f"{remote} is not a GitHub repository: {url}")
    return m.group(1)


def _slug(remote: str) -> str:
    try:
        return repo_slug(remote)
    except ProposeError:
        return ""


def _project_slug() -> str:
    return _slug("upstream") or PROJECT_SLUG


def _base_ref() -> str:
    return "origin/main" if git("rev-parse", "--verify", "-q", "origin/main", check=False) else "main"


def _blob(spec: str) -> str:
    """The blob id of `<commit>:<path>`, or '' if that commit has no such file."""
    return git("rev-parse", "-q", "--verify", spec, check=False)


def _file_blob(path: str) -> str:
    """The blob id the working-tree file would have, or '' if it is missing."""
    return git("hash-object", "--", path, check=False) if (REPO_ROOT / path).is_file() else ""


def _thumbnail_files(pid: str, thumbnail) -> list[str]:
    """The paper's thumbnail and its WebP sibling, as repository paths.

    The value comes from a paper file, which is untrusted: anything that is
    not a plain file directly under assets/thumbnails/ is refused, so a path
    with '..' in it (or a link) cannot put some other local file into a commit.
    """
    thumbnail = str(thumbnail or "")
    if not thumbnail:
        return []
    if not THUMBNAIL_RE.fullmatch(thumbnail):
        raise ProposeError(f"{pid}: the thumbnail must be a file directly under assets/thumbnails/, not '{thumbnail}'")
    root = (REPO_ROOT / "assets" / "thumbnails").resolve()
    found = []
    for suffix in dict.fromkeys((Path(thumbnail).suffix, ".webp")):
        source = (REPO_ROOT / thumbnail).with_suffix(suffix)
        if not source.is_file():
            continue
        if source.is_symlink() or source.resolve().parent != root:
            raise ProposeError(f"{pid}: {source.relative_to(REPO_ROOT)} is a link or lies outside assets/thumbnails/")
        found.append(source.relative_to(REPO_ROOT).as_posix())
    return found


def pending_changes() -> dict:
    """Paper files this checkout adds or edits relative to main, committed or not.

    Compared with where this checkout left main (the merge base), so a paper
    someone else changed on main since then is not listed as yours. Each has a
    status: 'new', 'edited', 'proposed' (identical to what this checkout last
    pushed to a pull-request branch) or 'stale' (main holds another version
    that this checkout has not seen). A copy identical to main is not listed.
    """
    base = _base_ref()
    fork = git("merge-base", base, "HEAD", check=False) or base
    rel = DATA_DIR.relative_to(REPO_ROOT).as_posix()
    status: dict[str, str] = {}
    deleted: list[str] = []
    for line in git("-c", "core.quotepath=off", "diff", "--no-renames", "--name-status", "--diff-filter=AMD",
                    fork, "--", rel, check=False).splitlines():
        code, _, name = line.partition("\t")
        if not name.endswith(".yaml"):
            continue
        if code.startswith("D"):
            deleted.append(Path(name).stem)
        else:
            status[Path(name).stem] = "new" if code.startswith("A") else "edited"
    for name in git("-c", "core.quotepath=off", "ls-files", "--others", "--exclude-standard", "--", rel,
                    check=False).splitlines():
        if name.endswith(".yaml"):
            status[Path(name).stem] = "new"
    proposed = git("for-each-ref", "--format=%(refname)", PROPOSED_REFS, check=False).splitlines()
    papers = {p["id"]: p for p in load_papers(fill_defaults=False)}
    listed = []
    for pid in sorted(status):
        if pid not in papers:
            continue
        path = f"{rel}/{pid}.yaml"
        local, on_base, at_fork = _file_blob(path), _blob(f"{base}:{path}"), _blob(f"{fork}:{path}")
        if local == on_base:
            continue                    # already on main: a copy left behind by a merged pull request
        state = status[pid]
        if on_base != at_fork:
            state = "stale"             # main moved on for this paper; sharing this copy would undo that
        elif any(_blob(f"{ref}:{path}") == local for ref in proposed):
            state = "proposed"
        listed.append({"id": pid, "title": papers[pid].get("title", ""), "status": state,
                       "primary_category": papers[pid].get("primary_category", ""),
                       "subthemes": papers[pid].get("subthemes") or []})
    return {"base": base, "branch": git("rev-parse", "--abbrev-ref", "HEAD", check=False),
            "papers": listed, "deleted": sorted(set(deleted) - set(status))}


def _one_line(text, limit: int = 300) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _inert(text: str) -> str:
    """Text for a commit message or a pull request body that GitHub will not act on.

    Titles come from registries and scope notes from a language model. Left as
    they are, '@name' notifies that account and '#12' links (or, after a
    closing word, closes) that issue. A zero-width space after the sign keeps
    the text readable and takes its meaning away.
    """
    return re.sub(r"([@#])(?=\w)", "\\1\u200b", text)


def _branch_name(ids: list[str]) -> str:
    if len(ids) <= 2:
        return "add/" + "-".join(ids)
    import hashlib
    digest = hashlib.sha1("\n".join(sorted(ids)).encode()).hexdigest()[:6]
    return f"add/{ids[0]}-and-{len(ids) - 1}-more-{digest}"     # the digest tells two batches with the same first id apart


def _fast_forward(target: str) -> tuple[bool, str]:
    """Move the checked-out branch forward to `target`, or change nothing and say why not.

    Files the incoming commits bring that the checkout already holds with the
    same content (an untracked copy of a paper that has meanwhile reached main)
    would make git refuse. Staging exactly those first turns the fast-forward
    into a no-op for them. Nothing in the working tree is ever overwritten.
    """
    incoming = git("-c", "core.quotepath=off", "diff", "--name-only", "HEAD", target, check=False).splitlines()
    staged = set(git("-c", "core.quotepath=off", "diff", "--cached", "--name-only", check=False).splitlines())
    same = [p for p in incoming if p not in staged and _file_blob(p) and _file_blob(p) == _blob(f"{target}:{p}")
            and _blob(f"HEAD:{p}") != _blob(f"{target}:{p}")]
    if same:
        git("add", "--", *same, check=False)
    merged = subprocess.run(["git", "merge", "--ff-only", target], cwd=REPO_ROOT, capture_output=True, text=True)
    if merged.returncode == 0:
        return True, ""
    if same:                            # leave the index as it was found
        git("reset", "-q", "--", *same, check=False)
    return False, _reason(merged.stderr or merged.stdout)


def propose(ids: list[str], *, push: bool = True, ai_assisted: bool = True,
            notes: dict | None = None, direct: bool = False) -> dict:
    """Commit the given papers on top of origin/main, in a worktree of their own.

    Default: pushed as branch `add/...`, with a pull request opened (or its
    URL returned). `direct`: validated and pushed to main itself. `notes` maps
    an id to one line on why the paper is in scope, for the description.

    A ProposeError carries `checkout_updated`: True when a direct commit had
    already fast-forwarded the checkout before it failed. Whoever holds a copy
    of the paper files (the editor's page) must then load them again.
    """
    progress = {"synced": 0}
    try:
        return _propose(ids, progress, push=push, ai_assisted=ai_assisted, notes=notes, direct=direct)
    except ProposeError as failure:
        failure.checkout_updated = bool(progress["synced"])
        raise


def _propose(ids: list[str], progress: dict, *, push: bool, ai_assisted: bool, notes: dict | None, direct: bool) -> dict:
    ids = list(dict.fromkeys(str(i) for i in ids))
    papers = {p["id"]: p for p in load_papers(fill_defaults=False)}
    unknown = [i for i in ids if i not in papers or not ID_RE.fullmatch(i)]
    if unknown:
        raise ProposeError(f"no such paper(s): {unknown}. Save the database first.")
    notes = {str(k): _one_line(v) for k, v in (notes or {}).items() if _one_line(v)}
    rel = DATA_DIR.relative_to(REPO_ROOT).as_posix()
    wanted = {pid: [f"{rel}/{pid}.yaml", *_thumbnail_files(pid, papers[pid].get("thumbnail"))] for pid in ids}

    origin, project = _slug("origin"), _project_slug()
    is_fork = bool(origin) and origin.lower() != project.lower()
    if direct and not push:
        raise ProposeError("a direct commit to main is a push by definition")
    if direct and is_fork:
        raise ProposeError(f"origin is {origin}, not the project ({project}): committing to its main would only "
                           f"change your own copy. Open a pull request instead.")

    git("worktree", "prune", check=False)       # a worktree left by an editor that was killed mid-way
    fetched = _remote(["fetch", "origin", "main"], timeout=FETCH_TIMEOUT)
    base = _base_ref()
    on_main = git("rev-parse", "--abbrev-ref", "HEAD", check=False) == "main"
    synced = 0
    if direct:
        if fetched.returncode != 0 or base != "origin/main":
            raise ProposeError("could not reach origin to see where main is:\n" + _reason(fetched.stderr))
        if on_main:
            ahead = git("rev-list", "--count", "origin/main..HEAD", check=False) or "0"
            if ahead != "0":
                raise ProposeError(f"your local main has {ahead} commit(s) that are not on origin/main. Push or "
                                   f"drop them first, or open a pull request instead.")
            behind = int(git("rev-list", "--count", "HEAD..origin/main", check=False) or 0)
            if behind:
                # Level first: what is committed must be an edit of what main holds now.
                ok, why = _fast_forward("origin/main")
                if not ok:
                    raise ProposeError(f"your checkout is {behind} commit(s) behind origin/main and could not be "
                                       f"brought up to date:\n{why}\nNothing was pushed. Sort that out (commit, "
                                       f"stash or remove the files named), run `git pull`, reload the editor and "
                                       f"try again.")
                synced = progress["synced"] = behind
    fork = git("merge-base", base, "HEAD", check=False) or base

    # A pull-request branch that already exists is added to, never replaced --
    # provided its tip is the commit this checkout pushed last.
    branch, start = _branch_name(ids), base
    if not direct and push:
        seen = _remote(["fetch", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}"], timeout=FETCH_TIMEOUT)
        tip = git("rev-parse", "-q", "--verify", f"refs/remotes/origin/{branch}", check=False) if seen.returncode == 0 else ""
        if tip:
            if tip != git("rev-parse", "-q", "--verify", f"{PROPOSED_REFS}/{branch}", check=False):
                raise ProposeError(f"origin already has a branch {branch} whose last commit was not pushed from this "
                                   f"checkout. Update that pull request by hand, or delete the branch and try again.")
            start = tip
    elif not direct and git("rev-parse", "-q", "--verify", f"refs/heads/{branch}", check=False):
        start = branch                          # --no-push: carry on from the local branch

    with tempfile.TemporaryDirectory(prefix="xrai-propose-") as tmp:
        work = Path(tmp) / "wt"
        git("worktree", "add", "--detach", str(work), start)
        try:
            for pid, paths in wanted.items():
                for path in paths:
                    local, at_start = _file_blob(path), _blob(f"{start}:{path}")
                    at_fork, at_base = _blob(f"{fork}:{path}"), _blob(f"{base}:{path}")
                    if local == at_start or (at_fork and local == at_fork):
                        continue                # nothing of yours to share in this file
                    if at_base != at_fork and local != at_base:
                        raise ProposeError(
                            f"main has changed {path} since this checkout was last updated, and your copy differs "
                            f"from it. Sharing it would undo that change. Run `git pull`, reload the editor and "
                            f"redo your edit to {pid}.")
                    (work / path).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(REPO_ROOT / path, work / path)
                    git("add", "--", path, cwd=work)

            staged = set(git("-c", "core.quotepath=off", "diff", "--cached", "--name-only", cwd=work).splitlines())
            if not staged:
                if start not in (base, branch):
                    return _links({"branch": branch, "files": [], "pushed": True, "pr_url": None, "unchanged": True},
                                  branch, origin, project, is_fork, "", "", work)
                raise ProposeError("these papers are already identical on main; nothing to propose")

            # The message names what the commit holds, not what was ticked.
            carried = [pid for pid, paths in wanted.items() if staged & set(paths)]
            added = [pid for pid in carried if not _blob(f"{start}:{rel}/{pid}.yaml")]
            verb = "Add" if len(added) == len(carried) else "Update" if not added else "Add or update"
            subject = (f"{verb} {carried[0]}: {_inert(_one_line(papers[carried[0]]['title'], 60))}" if len(carried) == 1
                       else f"{verb} {len(carried)} papers")
            body_lines = [f"- `{i}`: {_inert(_one_line(papers[i]['title'], 400))} ({papers[i]['primary_category']}; "
                          f"{', '.join(papers[i].get('subthemes') or [])})"
                          + (f"\n  In scope: {_inert(notes[i])}" if i in notes else "") for i in carried]
            note = ("Prepared with the XRAI4AEC web editor. Facts were taken from registries where available; "
                    "the classification and the scope notes were suggested by a language model and checked by "
                    "the contributor."
                    if ai_assisted else "Prepared with the XRAI4AEC web editor.")
            message = subject + "\n\n" + "\n".join(body_lines)
            if direct:
                # Nobody reviews this commit, so it says itself how it was made.
                message += "\n\n" + note
            git("commit", "-m", message, cwd=work)
            files = git("show", "--name-only", "--format=", "HEAD", cwd=work).split("\n")
            sha = git("rev-parse", "HEAD", cwd=work)

            if direct:
                return _push_to_main(work, files, sha, on_main, synced)

            result = {"branch": branch, "files": files, "pushed": False, "pr_url": None}
            if not push:
                git("branch", "-f", branch, sha)        # a fast-forward: the commit was built on that branch
                return result
            pushed = _remote(["push", "origin", f"{sha}:refs/heads/{branch}"], cwd=work, timeout=PUSH_TIMEOUT)
            if pushed.returncode != 0:
                result["error"] = (f"The push of branch {branch} failed:\n{_reason(pushed.stderr)}\nNothing was "
                                   f"pushed and your files are unchanged: try again when the remote answers.")
                return result
            git("update-ref", f"{PROPOSED_REFS}/{branch}", sha, check=False)
            result["pushed"] = True
            body = "## Papers\n\n" + "\n".join(body_lines) + "\n\n## AI assistance\n\n" + note + "\n"
            return _links(result, branch, origin, project, is_fork, subject, body, work)
        finally:
            git("worktree", "remove", "--force", str(work), check=False)


def _links(result: dict, branch: str, origin: str, project: str, is_fork: bool, subject: str, body: str,
           work: Path) -> dict:
    """Open the pull request with `gh`, or say where to open it. In a fork's clone it targets the project."""
    if not origin:
        return result               # pushed, but origin is not on GitHub: no pull request to open
    head = f"{origin.split('/')[0]}:{branch}" if is_fork else branch
    if shutil.which("gh"):
        if subject:
            made = subprocess.run(["gh", "pr", "create", "--repo", project, "--head", head, "--base", "main",
                                   "--title", subject, "--body", body], cwd=work, capture_output=True, text=True)
            if made.returncode == 0 and made.stdout.strip():
                result["pr_url"] = made.stdout.strip().splitlines()[-1]
                return result
        shown = subprocess.run(["gh", "pr", "view", head, "--repo", project, "--json", "url", "--jq", ".url"],
                               cwd=work, capture_output=True, text=True)       # it exists already
        if shown.returncode == 0 and shown.stdout.strip().startswith("https://"):
            result["pr_url"] = shown.stdout.strip()
            return result
    result["compare_url"] = f"https://github.com/{project}/compare/main...{head}?expand=1"
    return result


def _push_to_main(work: Path, files: list[str], sha: str, on_main: bool, synced: int) -> dict:
    """Validate the commit in `work`, push it to main, and bring a checkout on main up to it."""
    check = subprocess.run([sys.executable, "build.py", "--check"], cwd=work, capture_output=True, text=True,
                           env={**os.environ, "NO_COLOR": "1"})
    if check.returncode != 0:
        said = [line for line in re.sub(r"\x1b\[[0-9;]*m", "", check.stdout + check.stderr).splitlines() if line.strip()]
        raise ProposeError("not pushed: main with these papers would not pass `python build.py --check`.\n"
                           + "\n".join(said[-12:]))
    result = {"branch": "main", "files": files, "pushed": False, "pr_url": None, "direct": True,
              "commit": sha[:7], "checkout_updated": bool(synced)}
    pushed = _remote(["push", "origin", f"{sha}:refs/heads/main"], cwd=work, timeout=PUSH_TIMEOUT)
    if pushed.returncode != 0:
        said = _reason(pushed.stderr)
        refused = re.search(r"rejected|protected|denied|not permitted|GH0\d\d|403", said, re.I)
        result["error"] = (f"The push to main {'was refused' if refused else 'failed'}:\n{said}\nNothing was pushed."
                           + (" Open a pull request instead." if refused else ""))
        return result
    result["pushed"] = True
    before = (f"Your checkout was first brought up to date with origin/main ({synced} commit"
              f"{'' if synced == 1 else 's'}). " if synced else "")
    if not on_main:
        result["local"] = "Your checkout is on another branch, so it was left as it is."
        return result
    ok, why = _fast_forward(sha)
    result["local"] = (before + "Your local main is up to date with it." if ok else
                       f"{before}Pushed, but your local main could not be fast-forwarded:\n{why}\n"
                       f"Before the next `git pull`, commit, stash or remove the files named.")
    return result


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--list" in sys.argv:
        changes = pending_changes()
        for p in changes["papers"]:
            print(f"{p['status']:8s} {p['id']:34s} {p['title'][:70]}")
        for pid in changes["deleted"]:
            print(f"{'deleted':8s} {pid:34s} (deletions and renames are not shared from here)")
        print(f"{len(changes['papers'])} paper file(s) differ from {changes['base']}")
        return 0
    if not args:
        print(__doc__)
        return 1
    try:
        result = propose(args, push="--no-push" not in sys.argv, direct="--direct" in sys.argv)
    except ProposeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for k, v in result.items():
        print(f"{k}: {v}")
    return 0 if not result.get("error") else 2


if __name__ == "__main__":
    sys.exit(main())
