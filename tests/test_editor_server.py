"""The web editor's server: who may POST to it, the bulk-import endpoints, and saving.

A real server on a free loopback port, in this process. Nothing here writes to
the database: the endpoints that would are either refused before they start or
have their side effects replaced.
"""
import json
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

from conftest import make_paper
from database import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT))
from src import bulk_import as server_bulk  # noqa: E402  (the module object the server uses)
from src import web_editor_server as server  # noqa: E402


@pytest.fixture
def editor(monkeypatch):
    monkeypatch.chdir(REPO_ROOT)
    httpd = server.EditorServer(("127.0.0.1", 0), server.WebEditorHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def call(port, path, payload=None, with_headers=False, **headers):
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
                                     headers={"Content-Type": "application/json",
                                              **{k.replace("_", "-"): v for k, v in headers.items()}})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            answer = (response.status, json.loads(response.read()))
            return (*answer, dict(response.headers)) if with_headers else answer
    except urllib.error.HTTPError as error:
        answer = (error.code, json.loads(error.read() or b"{}"))
        return (*answer, dict(error.headers)) if with_headers else answer


# ---- only the editor's own page may change anything -------------------------

@pytest.mark.parametrize("path", ["/api/papers", "/api/propose", "/api/ingest", "/api/bulk/start", "/api/bulk/cancel",
                                  "/api/thumbnail"])
def test_a_post_from_another_site_is_refused_before_anything_happens(editor, path, monkeypatch):
    def unreachable(*args, **kwargs):
        raise AssertionError("the request was acted on")

    monkeypatch.setattr(server, "save_papers", unreachable)
    monkeypatch.setattr(server, "build_thumbnail", unreachable)
    monkeypatch.setattr(server_bulk, "start_job", unreachable)
    status, body = call(editor, path, [make_paper()] if path == "/api/papers" else {"ids": ["kerbl20233d"], "direct": True},
                        Origin="https://evil.example")
    assert status == 403 and "editor's own page" in body["error"]


def test_which_origins_and_hosts_count_as_the_editor(editor):
    ask = lambda **headers: call(editor, "/api/bulk/cancel", {"id": "nope"}, **headers)[0]  # noqa: E731
    assert ask() == 200                                              # no browser: curl, scripts
    assert ask(Origin=f"http://localhost:{editor}") == 200
    assert ask(Origin=f"http://127.0.0.1:{editor}") == 200
    assert ask(Origin=f"http://localhost:{editor + 1}") == 403       # another local server's page
    assert ask(Origin=f"https://localhost:{editor}") == 403
    assert ask(Origin="null") == 403                                 # a sandboxed frame or a local file
    assert ask(Origin="http://localhost:notaport") == 403
    assert ask(Host="evil.example") == 403                           # DNS rebinding: a foreign name for this address
    assert ask(Host=f"evil.example:{editor}") == 403
    # Through a forwarded port the browser's address differs from the one the server listens on; the
    # page is still the editor's own when its origin is the address the request was sent to.
    assert ask(Host="localhost:9000", Origin="http://localhost:9000") == 200
    assert ask(Host="localhost:9000", Origin="http://localhost:9001") == 403
    assert ask(Host="[::1]:9000", Origin="http://[::1]:9000") == 200
    assert ask(Host="localhost", Origin="http://localhost") == 200   # forwarded to port 80: no port on either


def test_the_api_cannot_be_read_by_another_sites_page(editor):
    """A page elsewhere can make the browser send a GET here; it must get nothing, and cause nothing."""
    for path in ("/api/papers", "/api/bulk/status", "/api/changes", "/api/taxonomy", "/api/llm"):
        assert call(editor, path, Sec_Fetch_Site="cross-site")[0] == 403, path
        assert call(editor, path, Sec_Fetch_Site="same-site")[0] == 403, path       # another local server's page
        assert call(editor, path, Host="evil.example")[0] == 403, path              # DNS rebinding
    status, _, headers = call(editor, "/api/bulk/status", with_headers=True, Sec_Fetch_Site="same-origin")
    assert status == 200 and "Access-Control-Allow-Origin" not in headers
    assert call(editor, "/api/bulk/status", Sec_Fetch_Site="none")[0] == 200         # typed into the address bar


def test_a_cover_is_only_rendered_for_a_real_id_and_a_web_link(editor, monkeypatch):
    rendered = []
    monkeypatch.setattr(server, "build_thumbnail", lambda pid, url: rendered.append((pid, url)) or (f"assets/thumbnails/{pid}.jpg", None))
    for bad_id in ("../../x", "/tmp/x", "new_paper_ab12", "kerbl 20233d", "kerbl20233d\nx", "", "Kerbl"):
        status, body = call(editor, "/api/thumbnail", {"id": bad_id, "url": "https://example.org/a.pdf"})
        assert status == 400 and "id" in body["error"], bad_id
    for bad_url in ("file:///etc/passwd", "ftp://x/a.pdf", "https://a.example/a.pdf https://b.example", ""):
        assert call(editor, "/api/thumbnail", {"id": "kerbl20233d", "url": bad_url})[0] == 400, bad_url
    assert rendered == []
    status, body = call(editor, "/api/thumbnail", {"id": "kerbl20233d", "url": "https://arxiv.org/pdf/2308.04079.pdf"})
    assert (status, body) == (200, {"thumbnail": "assets/thumbnails/kerbl20233d.jpg"})
    assert rendered == [("kerbl20233d", "https://arxiv.org/pdf/2308.04079.pdf")]


# ---- bulk import over HTTP ---------------------------------------------------

@pytest.fixture
def fake_run(monkeypatch):
    """Replace the search itself; the job machinery around it is the real one."""
    monkeypatch.setattr(server_bulk, "_JOBS", {})
    gate = threading.Event()
    seen = {}

    def run(report=None, should_stop=None, **params):
        seen.update(params)
        report("stage", stage="search", message="Searching...")
        gate.wait(10)
        if should_stop():
            return {"plan": {}, "counts": {}, "items": [], "stopped": True}
        item = {"key": "doi:10.1000/a1", "entry": {"id": "byron2026scan", "title": "Scan-to-BIM"}, "verdict": "match"}
        report("item", item=item)
        return {"plan": {}, "counts": {"match": 1}, "items": [item], "stopped": False}

    monkeypatch.setattr(server_bulk, "run", run)
    return gate, seen


def poll(port, job_id, until, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        _, snap = call(port, f"/api/bulk/status?id={job_id}")
        if snap["state"] in until:
            return snap
        time.sleep(0.02)
    raise AssertionError(f"job stayed {snap['state']}")


def test_a_bulk_import_is_started_polled_and_found_again_after_a_reload(editor, fake_run):
    gate, seen = fake_run
    assert call(editor, "/api/bulk/status")[1] == {"state": "none"}
    status, job = call(editor, "/api/bulk/start", {
        "prompt": "scan-to-BIM", "subthemes": ["Geometric 3D Reconstruction"], "max_papers": 5,
        "sources": ["arxiv"], "queries": [], "date_from": "2026-06-01", "unknown": "dropped"})
    assert status == 200 and job["state"] == "running"
    assert seen == {"prompt": "scan-to-BIM", "subthemes": ["Geometric 3D Reconstruction"], "max_papers": 5,
                    "sources": ["arxiv"], "date_from": "2026-06-01"}
    assert call(editor, "/api/bulk/start", {"prompt": "another"})[0] == 409      # one at a time
    assert poll(editor, job["id"], {"running"})["message"] == "Searching..."
    gate.set()
    done = poll(editor, job["id"], {"done"})
    assert [i["key"] for i in done["items"]] == ["doi:10.1000/a1"]
    assert call(editor, "/api/bulk/status")[1]["id"] == job["id"]                 # no id: the latest one


def test_a_bulk_import_can_be_stopped(editor, fake_run):
    gate, _ = fake_run
    _, job = call(editor, "/api/bulk/start", {"prompt": "scan-to-BIM"})
    assert call(editor, "/api/bulk/cancel", {"id": job["id"]})[0] == 200
    gate.set()
    assert poll(editor, job["id"], {"cancelled", "done"})["state"] == "cancelled"


def test_changed_papers_are_listed_for_the_share_dialog(editor):
    status, body = call(editor, "/api/changes")
    assert status == 200 and isinstance(body["papers"], list) and body["base"]


def test_the_editor_page_offers_bulk_import_and_sharing(editor):
    with urllib.request.urlopen(f"http://127.0.0.1:{editor}/", timeout=30) as response:
        page = response.read().decode("utf-8")
    for marker in ('id="btnBulkImport"', 'id="bulkModal"', 'id="queueBar"', 'id="shareModal"', 'id="btnShareDirect"'):
        assert marker in page


# ---- saving a paper that has no citation yet ---------------------------------

def test_saving_a_paper_whose_citation_must_be_resolved_reports_success(editor, monkeypatch):
    """Bulk imports arrive without BibTeX. The save resolves it, and used to
    crash afterwards because the resolver's result replaced the save's."""
    written = []
    monkeypatch.setattr(server, "save_papers",
                        lambda papers: written.extend(p["id"] for p in papers) or {"written": ["new2026paper"], "removed": []})
    commands = []

    def fake_subprocess(cmd, **kwargs):
        commands.append(cmd[1])
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr(server.subprocess, "run", fake_subprocess)
    entry = make_paper(id="new2026paper", title="A new paper about rooms", arxiv_id="2601.00001",
                       paper="https://example.org/n", bibtex="", publication_date="2026-01-05",
                       _review={"suggestion": {}})
    status, body = call(editor, "/api/papers", [entry])
    assert status == 200 and body["status"] == "ok", body
    assert "Saved 1 changed paper file(s)" in body["message"]
    assert written == ["new2026paper"]
    assert commands[:2] == ["src/bibtex_sync.py", "src/validate_yaml.py"]


def test_an_empty_save_is_still_refused(editor, monkeypatch):
    monkeypatch.setattr(server, "save_papers", lambda papers: pytest.fail("saved an empty database"))
    assert call(editor, "/api/papers", [])[0] == 400


def test_a_save_based_on_an_older_copy_of_the_database_is_refused(editor, monkeypatch):
    """After a git pull under the open editor, the page's copy lacks what arrived; saving it would delete that."""
    monkeypatch.setattr(server, "save_papers", lambda papers: pytest.fail("saved a stale copy over newer files"))
    status, papers, headers = call(editor, "/api/papers", with_headers=True)
    version = headers["X-Database-Version"]
    assert status == 200 and len(papers) > 100 and len(version) == 20

    monkeypatch.setattr(server, "database_version", lambda: "something-else-on-disk")
    status, body = call(editor, "/api/papers", papers, X_Database_Version=version)
    assert status == 409 and body["status"] == "stale" and "Nothing was saved" in body["error"]


def test_the_database_fingerprint_follows_the_files(tmp_path):
    import database
    database.write_paper(make_paper(), tmp_path)
    one = database.database_version(tmp_path)
    assert one == database.database_version(tmp_path)
    database.write_paper(make_paper(id="other2026paper", title="Another"), tmp_path)
    two = database.database_version(tmp_path)
    (tmp_path / "other2026paper.yaml").unlink()
    assert two != one and database.database_version(tmp_path) == one


def test_saved_results_are_listed_for_the_dialog(editor, monkeypatch, tmp_path):
    monkeypatch.setattr(server_bulk, "SAVED_DIR", tmp_path)
    monkeypatch.setattr(server_bulk, "_JOBS", {})
    (tmp_path / "folder-abc.json").write_text(json.dumps({"id": "folder-abc", "title": "Survey", "kind": "folder",
                                                          "saved": "2026-12-04T10:00:00", "items": [{}, {}]}))
    status, body = call(editor, "/api/bulk/saved")
    assert status == 200 and body["results"] == [{"id": "folder-abc", "title": "Survey", "saved": "2026-12-04T10:00:00",
                                                  "count": 2, "kind": "folder"}]
    assert call(editor, "/api/bulk/status?id=folder-abc")[1]["title"] == "Survey"
    assert call(editor, "/api/bulk/saved", Sec_Fetch_Site="cross-site")[0] == 403
