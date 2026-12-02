"""Sharing saved papers: what differs from main, a pull-request branch, a direct commit to main.

Every test works in a throwaway clone whose `origin` is a bare repository next
to it, so neither the real repository nor its remote is ever touched.
"""
import subprocess

import pytest

import database
import propose
from conftest import make_paper
from database import REPO_ROOT


def git(repo, *args) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """(clone, origin): a checkout on `main`, level with a bare origin of its own."""
    clone, origin = tmp_path / "repo", tmp_path / "origin.git"
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(REPO_ROOT), str(clone)], check=True)
    git(clone, "checkout", "-q", "-B", "main")           # whatever was checked out, call it main
    git(clone, "config", "user.email", "t@example.org")
    git(clone, "config", "user.name", "t")
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    git(clone, "remote", "set-url", "origin", str(origin))
    git(clone, "push", "-q", "origin", "main")
    git(clone, "fetch", "-q", "origin")
    monkeypatch.setattr(propose, "REPO_ROOT", clone)
    monkeypatch.setattr(propose, "DATA_DIR", clone / "data" / "papers")
    monkeypatch.setattr(propose, "load_papers",
                        lambda fill_defaults=False: database.load_papers(clone / "data" / "papers", fill_defaults=False))
    return clone, origin


def upstream_commit(origin, tmp_path, change, message="someone else's change"):
    """Somebody else pushes to origin's main; this checkout does not know yet."""
    other = tmp_path / f"other{len(list(tmp_path.glob('other*')))}"
    subprocess.run(["git", "clone", "-q", "-b", "main", str(origin), str(other)], check=True)
    git(other, "config", "user.email", "o@example.org")
    git(other, "config", "user.name", "o")
    change(other)
    git(other, "add", "-A")
    git(other, "commit", "-qm", message)
    git(other, "push", "-q", "origin", "main")
    return git(other, "rev-parse", "HEAD")


def edit_paper(repo, pid, old, new):
    path = repo / "data" / "papers" / f"{pid}.yaml"
    assert old in path.read_text()
    path.write_text(path.read_text().replace(old, new))


def add_paper(clone, **fields) -> dict:
    entry = make_paper(**{"id": "new2026paper", "title": "A new paper about rooms", "arxiv_id": "2601.00001",
                          "paper": "https://example.org/n", "bibtex": "@misc{new2026paper,\n  title = {x}\n}", **fields})
    database.write_paper(entry, clone / "data" / "papers")
    return entry


def test_pending_changes_lists_new_and_edited_papers_and_nothing_else(sandbox):
    clone, _ = sandbox
    assert propose.pending_changes()["papers"] == []
    add_paper(clone)
    kerbl = clone / "data" / "papers" / "kerbl20233d.yaml"
    kerbl.write_text(kerbl.read_text().replace("year: '2023'", "year: '2024'"))
    (clone / "README.md").write_text("not a paper\n")
    changes = propose.pending_changes()
    assert changes["branch"] == "main" and changes["base"] == "origin/main"
    assert [(p["id"], p["status"]) for p in changes["papers"]] == [("kerbl20233d", "edited"), ("new2026paper", "new")]
    assert changes["papers"][1]["title"] == "A new paper about rooms"

    # Committed but not pushed still differs from main.
    git(clone, "add", "data/papers/new2026paper.yaml")
    git(clone, "commit", "-qm", "local")
    assert [p["id"] for p in propose.pending_changes()["papers"]] == ["kerbl20233d", "new2026paper"]


def test_a_pull_request_branch_carries_several_papers_and_their_scope_notes(sandbox):
    clone, origin = sandbox
    add_paper(clone)
    add_paper(clone, id="other2026paper", title="Another paper about rooms", arxiv_id="2601.00002",
              paper="https://example.org/o", bibtex="@misc{other2026paper,\n  title = {y}\n}")
    result = propose.propose(["new2026paper", "other2026paper", "new2026paper"],
                             notes={"new2026paper": "about rooms,\nand uses  AI", "unrelated": "ignored"})
    assert result["branch"] == "add/new2026paper-other2026paper" and result["pushed"]
    assert sorted(result["files"]) == ["data/papers/new2026paper.yaml", "data/papers/other2026paper.yaml"]
    message = git(origin, "log", "-1", "--format=%B", "add/new2026paper-other2026paper")
    assert message.startswith("Add 2 papers")
    assert "- `new2026paper`: A new paper about rooms" in message
    assert "  In scope: about rooms, and uses AI" in message and "ignored" not in message
    assert git(origin, "rev-parse", "main") == git(clone, "rev-parse", "origin/main")      # main itself untouched
    assert "?? data/papers/new2026paper.yaml" in git(clone, "status", "--porcelain")       # and so is the checkout


def test_a_direct_commit_lands_on_main_and_leaves_the_checkout_clean_and_level(sandbox):
    clone, origin = sandbox
    add_paper(clone)
    kerbl = clone / "data" / "papers" / "kerbl20233d.yaml"
    kerbl.write_text(kerbl.read_text().replace("- 3DGS", "- 3DGS\n- NeRF"))            # an edit to an existing entry
    (clone / "README.md").write_text("an unrelated local edit\n")
    before = git(origin, "rev-parse", "main")

    result = propose.propose(["new2026paper", "kerbl20233d"], direct=True, notes={"new2026paper": "rooms and AI"})

    assert result["direct"] and result["pushed"] and result["branch"] == "main" and "error" not in result
    assert sorted(result["files"]) == ["data/papers/kerbl20233d.yaml", "data/papers/new2026paper.yaml"]
    assert git(origin, "rev-parse", "main") != before
    assert git(origin, "rev-parse", "main").startswith(result["commit"])
    message = git(origin, "log", "-1", "--format=%B", "main")
    assert message.startswith("Add or update 2 papers") and "In scope: rooms and AI" in message
    assert "checked by the contributor" in message                  # nobody reviews it, so it says how it was made
    assert result["checkout_updated"] is False                      # nothing but this commit reached the checkout
    assert git(origin, "rev-list", "--count", f"{before}..main") == "1"
    # The checkout follows: same commit, the papers tracked and clean, the unrelated edit still there.
    assert git(clone, "rev-parse", "HEAD") == git(origin, "rev-parse", "main")
    assert git(clone, "status", "--porcelain") == "M README.md"
    assert "up to date" in result["local"]
    assert propose.pending_changes()["papers"] == []
    assert git(clone, "branch", "--list", "add/*") == ""            # no branch left behind


def test_a_direct_commit_that_would_break_main_is_not_pushed(sandbox):
    clone, origin = sandbox
    add_paper(clone, tags=["not a tag in the taxonomy"])
    before = git(origin, "rev-parse", "main")
    with pytest.raises(propose.ProposeError) as failure:
        propose.propose(["new2026paper"], direct=True)
    assert "build.py --check" in str(failure.value) and "not a tag in the taxonomy" in str(failure.value)
    assert git(origin, "rev-parse", "main") == before == git(clone, "rev-parse", "HEAD")
    assert git(clone, "status", "--porcelain") == "?? data/papers/new2026paper.yaml"
    assert git(clone, "worktree", "list").count("\n") == 0          # the scratch worktree is gone


def test_a_direct_commit_is_refused_while_local_main_has_unpushed_commits(sandbox):
    clone, origin = sandbox
    (clone / "notes.txt").write_text("x\n")
    git(clone, "add", "notes.txt")
    git(clone, "commit", "-qm", "not pushed")
    add_paper(clone)
    before = git(origin, "rev-parse", "main")
    with pytest.raises(propose.ProposeError, match="1 commit"):
        propose.propose(["new2026paper"], direct=True)
    assert git(origin, "rev-parse", "main") == before


def test_a_push_to_main_that_the_remote_refuses_changes_nothing(sandbox):
    clone, origin = sandbox
    hook = origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 'GH006: Protected branch update failed' >&2\nexit 1\n")
    hook.chmod(0o755)
    add_paper(clone)
    before = git(origin, "rev-parse", "main")
    result = propose.propose(["new2026paper"], direct=True)
    assert not result["pushed"] and "refused" in result["error"] and "pull request" in result["error"]
    assert git(origin, "rev-parse", "main") == before == git(clone, "rev-parse", "HEAD")
    assert git(clone, "status", "--porcelain") == "?? data/papers/new2026paper.yaml"


def test_a_direct_commit_from_another_branch_leaves_that_checkout_alone(sandbox):
    clone, origin = sandbox
    git(clone, "checkout", "-q", "-b", "feature")
    add_paper(clone)
    head = git(clone, "rev-parse", "HEAD")
    result = propose.propose(["new2026paper"], direct=True)
    assert result["pushed"] and "another branch" in result["local"]
    assert git(origin, "log", "-1", "--format=%s", "main").startswith("Add new2026paper")
    assert git(clone, "rev-parse", "HEAD") == head and git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "feature"


def test_proposing_a_paper_that_was_never_saved_is_an_error(sandbox):
    with pytest.raises(propose.ProposeError, match="no such paper"):
        propose.propose(["ghost2026paper"], direct=True)


# ---- a checkout that is behind main ------------------------------------------

@pytest.mark.parametrize("direct", [False, True])
def test_a_stale_copy_is_never_shared_over_a_newer_one_on_main(sandbox, tmp_path, direct):
    clone, origin = sandbox
    upstream_commit(origin, tmp_path, lambda repo: edit_paper(repo, "kerbl20233d", "year: '2023'", "year: '2024'"))
    edit_paper(clone, "kerbl20233d", "- 3DGS", "- 3DGS\n- NeRF")           # the same paper, edited here on the old version
    before = git(origin, "rev-parse", "main")
    with pytest.raises(propose.ProposeError) as refusal:
        propose.propose(["kerbl20233d"], direct=direct)
    assert "kerbl20233d" in str(refusal.value) and ("behind" in str(refusal.value) or "undo" in str(refusal.value))
    assert git(origin, "rev-parse", "main") == before                      # the newer version is still what main holds
    assert git(origin, "branch", "--list", "add/*") == ""
    assert git(clone, "status", "--porcelain") == "M data/papers/kerbl20233d.yaml"       # and nothing here was touched
    assert git(clone, "diff", "--cached", "--name-only") == ""


def test_a_thumbnail_replaced_on_main_is_not_put_back(sandbox, tmp_path):
    clone, origin = sandbox
    thumb = "assets/thumbnails/kerbl20233d.jpg"
    upstream_commit(origin, tmp_path, lambda repo: (repo / thumb).write_bytes(b"a better cover"))
    edit_paper(clone, "kerbl20233d", "- 3DGS", "- 3DGS\n- NeRF")           # only the entry is edited here
    result = propose.propose(["kerbl20233d"])
    assert result["files"] == ["data/papers/kerbl20233d.yaml"]              # the old cover stayed out of the commit
    assert git(origin, "log", "-1", "--format=%s", result["branch"]).startswith("Update kerbl20233d")


def test_a_direct_commit_first_brings_a_checkout_that_is_behind_up_to_date(sandbox, tmp_path):
    clone, origin = sandbox

    def theirs(repo):
        database.write_paper(make_paper(id="their2026paper", title="Their paper about halls", arxiv_id="2601.00009",
                                        paper="https://example.org/t", bibtex="@misc{their2026paper,\n  title = {t}\n}"),
                             repo / "data" / "papers")
        edit_paper(repo, "kerbl20233d", "year: '2023'", "year: '2024'")

    upstream_commit(origin, tmp_path, theirs)
    # The paper someone merged is still lying here as an untracked copy, as after a pull request from the editor.
    database.write_paper(make_paper(id="their2026paper", title="Their paper about halls", arxiv_id="2601.00009",
                                    paper="https://example.org/t", bibtex="@misc{their2026paper,\n  title = {t}\n}"),
                         clone / "data" / "papers")
    add_paper(clone)
    assert [p["id"] for p in propose.pending_changes()["papers"]] == ["new2026paper", "their2026paper"]   # before the fetch
    result = propose.propose(["new2026paper"], direct=True)
    assert result["pushed"] and result["checkout_updated"] and "brought up to date" in result["local"]
    assert git(clone, "rev-parse", "HEAD") == git(origin, "rev-parse", "main")
    assert git(clone, "status", "--porcelain") == ""                        # their copy is tracked now, not in the way
    assert "year: '2024'" in (clone / "data" / "papers" / "kerbl20233d.yaml").read_text()
    assert git(origin, "show", "--name-only", "--format=", "main") == "data/papers/new2026paper.yaml"
    assert propose.pending_changes()["papers"] == []


def test_a_checkout_that_cannot_be_brought_up_to_date_stops_the_direct_commit(sandbox, tmp_path):
    clone, origin = sandbox
    upstream_commit(origin, tmp_path, lambda repo: (repo / "README.md").write_text("their readme\n"))
    (clone / "README.md").write_text("my readme\n")                        # a local edit the incoming commit collides with
    git(clone, "add", "MAINTAINERS.md")                                     # nothing staged by the user may be unstaged
    add_paper(clone)
    before = git(origin, "rev-parse", "main")
    with pytest.raises(propose.ProposeError) as refusal:
        propose.propose(["new2026paper"], direct=True)
    assert "1 commit(s) behind" in str(refusal.value) and "README.md" in str(refusal.value)
    assert "Nothing was pushed" in str(refusal.value)
    assert git(origin, "rev-parse", "main") == before
    assert git(clone, "status", "--porcelain") == "M README.md\n?? data/papers/new2026paper.yaml"


# ---- what may go into a commit -------------------------------------------------

@pytest.mark.parametrize("thumbnail", ["assets/thumbnails/../../README.md", "assets/thumbnails/sub/x.jpg",
                                       "assets/thumbnails/.hidden.jpg", "/etc/hostname"])
def test_a_thumbnail_path_that_leaves_its_directory_is_refused(sandbox, thumbnail):
    clone, origin = sandbox
    add_paper(clone, thumbnail=thumbnail)
    (clone / "README.webp").write_bytes(b"private")
    with pytest.raises(propose.ProposeError, match="thumbnail"):
        propose.propose(["new2026paper"])
    assert git(origin, "branch", "--list", "add/*") == ""


def test_a_thumbnail_that_is_a_link_is_refused(sandbox):
    clone, origin = sandbox
    add_paper(clone, thumbnail="assets/thumbnails/new2026paper.jpg")
    (clone / "assets" / "thumbnails" / "new2026paper.jpg").symlink_to(clone / "README.md")
    with pytest.raises(propose.ProposeError, match="link"):
        propose.propose(["new2026paper"])


def test_names_and_issue_numbers_in_titles_and_notes_cannot_notify_or_close_anything(sandbox):
    clone, origin = sandbox
    add_paper(clone, title="Rooms by @someone, fixes #12")
    result = propose.propose(["new2026paper"], direct=True, notes={"new2026paper": "Closes #3, cc @maintainer"})
    message = git(origin, "log", "-1", "--format=%B", "main")
    assert result["pushed"] and "@someone" not in message and "#12" not in message and "@maintainer" not in message
    assert "@​someone" in message and "#​3" in message               # still readable
    assert "Rooms by @someone" in (clone / "data" / "papers" / "new2026paper.yaml").read_text()      # the entry itself is exact


# ---- pull requests that are updated, and what the list shows --------------------

def test_proposing_the_same_papers_again_updates_the_pull_request_branch(sandbox):
    clone, origin = sandbox
    add_paper(clone)
    first = propose.propose(["new2026paper"])
    assert first["pushed"] and git(clone, "branch", "--list", "add/*") == ""        # no local branch is made
    assert [(p["id"], p["status"]) for p in propose.pending_changes()["papers"]] == [("new2026paper", "proposed")]

    again = propose.propose(["new2026paper"])                                       # nothing changed since
    assert again["pushed"] and again.get("unchanged") and "error" not in again
    assert git(origin, "rev-list", "--count", "main..add/new2026paper") == "1"

    edit_paper(clone, "new2026paper", "A new paper about rooms", "A new paper about rooms and halls")
    assert propose.pending_changes()["papers"][0]["status"] == "new"                # the reviewer's correction, not yet pushed
    update = propose.propose(["new2026paper"])
    assert update["pushed"] and "error" not in update
    assert git(origin, "rev-list", "--count", "main..add/new2026paper") == "2"      # added to, not replaced
    assert git(origin, "log", "-1", "--format=%s", "add/new2026paper").startswith("Update new2026paper")
    assert "rooms and halls" in git(origin, "show", "add/new2026paper:data/papers/new2026paper.yaml")


def test_a_branch_someone_else_pushed_to_is_left_alone(sandbox, tmp_path):
    clone, origin = sandbox
    add_paper(clone)
    propose.propose(["new2026paper"])
    reviewer = tmp_path / "reviewer"
    subprocess.run(["git", "clone", "-q", "-b", "add/new2026paper", str(origin), str(reviewer)], check=True)
    git(reviewer, "config", "user.email", "r@example.org")
    git(reviewer, "config", "user.name", "r")
    edit_paper(reviewer, "new2026paper", "A new paper about rooms", "A new paper about rooms (fixed by the reviewer)")
    git(reviewer, "commit", "-qam", "reviewer's fix")
    git(reviewer, "push", "-q", "origin", "add/new2026paper")
    tip = git(origin, "rev-parse", "add/new2026paper")
    edit_paper(clone, "new2026paper", "A new paper about rooms", "A new paper about rooms and halls")
    with pytest.raises(propose.ProposeError, match="not pushed from this checkout"):
        propose.propose(["new2026paper"])
    assert git(origin, "rev-parse", "add/new2026paper") == tip


def test_two_batches_that_start_with_the_same_paper_get_branches_of_their_own():
    one, two = propose._branch_name(["a2026x", "b2026x", "c2026x"]), propose._branch_name(["a2026x", "b2026x", "d2026x"])
    assert one != two and one.startswith("add/a2026x-and-2-more-")
    assert propose._branch_name(["c2026x", "a2026x", "b2026x"]).rsplit("-", 1)[1] == one.rsplit("-", 1)[1]    # the same set
    assert propose._branch_name(["a2026x", "b2026x"]) == "add/a2026x-b2026x"


def test_the_list_tells_new_from_proposed_from_stale_and_names_deletions(sandbox, tmp_path):
    clone, origin = sandbox
    upstream_commit(origin, tmp_path, lambda repo: edit_paper(repo, "kerbl20233d", "year: '2023'", "year: '2024'"))
    git(clone, "fetch", "-q", "origin")
    edit_paper(clone, "kerbl20233d", "- 3DGS", "- 3DGS\n- NeRF")
    add_paper(clone)
    gone = sorted((clone / "data" / "papers").glob("*.yaml"))[0]
    gone.unlink()
    changes = propose.pending_changes()
    assert [(p["id"], p["status"]) for p in changes["papers"]] == [("kerbl20233d", "stale"), ("new2026paper", "new")]
    assert changes["deleted"] == [gone.stem]


# ---- forks, and remotes that do not answer ---------------------------------------

def test_in_a_clone_of_a_fork_the_pull_request_targets_the_project_and_main_is_out_of_reach(sandbox, monkeypatch):
    clone, origin = sandbox
    monkeypatch.setattr(propose, "_slug", lambda remote: "contributor/Awesome-XRAI-for-Architecture" if remote == "origin" else "")
    monkeypatch.setattr(propose.shutil, "which", lambda name: None)                 # no gh here
    add_paper(clone)
    before = git(origin, "rev-parse", "main")
    with pytest.raises(propose.ProposeError, match="not the project"):
        propose.propose(["new2026paper"], direct=True)
    assert git(origin, "rev-parse", "main") == before
    result = propose.propose(["new2026paper"])
    assert result["compare_url"] == (f"https://github.com/{propose.PROJECT_SLUG}/compare/main..."
                                     "contributor:add/new2026paper?expand=1")


def test_in_the_projects_own_clone_the_link_is_the_plain_branch(monkeypatch):
    monkeypatch.setattr(propose.shutil, "which", lambda name: None)
    result = propose._links({}, "add/x", propose.PROJECT_SLUG, propose.PROJECT_SLUG, False, "s", "b", REPO_ROOT)
    assert result["compare_url"] == f"https://github.com/{propose.PROJECT_SLUG}/compare/main...add/x?expand=1"
    assert propose._links({}, "add/x", "", propose.PROJECT_SLUG, False, "s", "b", REPO_ROOT) == {}     # origin not on GitHub


def test_a_remote_that_never_answers_is_given_up_on(sandbox):
    import time
    started = time.time()
    stuck = propose._remote(["-c", "alias.nap=!sleep 30", "nap"], timeout=1)
    assert stuck.returncode == 124 and "no answer" in stuck.stderr and time.time() - started < 10


def test_the_reason_shown_is_gits_error_not_its_last_line():
    said = ("To github.com:x/y.git\n ! [rejected]        HEAD -> add/x (non-fast-forward)\n"
            "error: failed to push some refs to 'github.com:x/y.git'\nhint: Updates were rejected because...\n"
            "hint: See the 'Note about fast-forwards' in 'git push --help' for details.\n")
    assert propose._reason(said) == (" ! [rejected]        HEAD -> add/x (non-fast-forward)\n"
                                     "error: failed to push some refs to 'github.com:x/y.git'")
    assert propose._reason("\x1b[31mFAILED\x1b[0m\n") == "FAILED"


def test_a_direct_commit_that_fails_after_updating_the_checkout_says_that_it_did(sandbox, tmp_path):
    """The editor's page holds a copy of the paper files; if they moved, it must reload even though nothing was pushed."""
    clone, origin = sandbox
    upstream_commit(origin, tmp_path, lambda repo: edit_paper(repo, "kerbl20233d", "year: '2023'", "year: '2024'"))
    add_paper(clone, tags=["not a tag in the taxonomy"])            # the check will refuse this
    before = git(origin, "rev-parse", "main")
    with pytest.raises(propose.ProposeError) as refusal:
        propose.propose(["new2026paper"], direct=True)
    assert "build.py --check" in str(refusal.value) and refusal.value.checkout_updated is True
    assert git(origin, "rev-parse", "main") == before == git(clone, "rev-parse", "HEAD")     # level, and nothing pushed
    assert "year: '2024'" in (clone / "data" / "papers" / "kerbl20233d.yaml").read_text()

    with pytest.raises(propose.ProposeError) as plain:              # this time there is nothing to catch up on
        propose.propose(["new2026paper"], direct=True)
    assert plain.value.checkout_updated is False
