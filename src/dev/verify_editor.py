#!/usr/bin/env python3
"""Browser-driven verification of the web editor's bulk import, review queue and share dialog.

Dev tooling only, like verify_site.py. Drives the system Chrome via Playwright.

    pip install playwright
    python src/dev/verify_editor.py

The editor is served from this checkout, but nothing it could change is real:
every request that writes, searches, renders or pushes is answered by this
script inside the browser, so the run needs no network and no model, and
leaves the database, the thumbnails and git alone. What is checked is the
page's own behaviour:

  * the dialog builds a correct request, and refuses an empty one
  * results are grouped by verdict, only the fitting ones ticked
  * text from the web is shown as text, never run as markup
  * queued papers carry the suggested classification and must be verified
  * a save writes the verified papers only (with their covers, rendered then),
    says which copy of the database it is based on, and reports a refusal
  * the share dialog refuses while edits are unsaved, shows what each status
    means, sends the chosen ids, the (editable) scope notes and the direct flag
  * dialogs take the focus, give it back, and close on Escape
  * a reloaded page finds the last search again
"""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sys.exit("playwright is not installed. Run: pip install playwright")

REPO_ROOT = Path(__file__).resolve().parents[2]
SHOTS = REPO_ROOT / ".verify-shots"
HOSTILE = '<img src=x onerror="window.__xss=1"> Scan-to-BIM <b>bold</b>'
THEME = "Reality Capture and Digital Twins"
SUB = "Floorplan Reconstruction and Parameterization"


def item(key, title, verdict, *, arxiv="", doi="", abstract="Point clouds of buildings become BIM with learning.",
         subthemes=(SUB,), reason="buildings and AI"):
    entry = {"id": "", "title": title, "authors": "Ada Byron, Carl Gauss", "year": "2026", "abstract": abstract,
             "paper": f"https://arxiv.org/pdf/{arxiv}.pdf" if arxiv else f"https://doi.org/{doi}",
             "publication_date": "2026-09-01", "date_source": "manual", "added_date": "2026-12-01T10:00:00"}
    entry.update({"arxiv_id": arxiv} if arxiv else {"doi": doi})
    classified = verdict in ("match", "other-theme", "out-of-scope")       # set-aside papers are not classified
    return {
        "key": key, "entry": entry, "duplicates": [], "verdict": verdict, "reason": reason,
        "provenance": {k: "registry" for k in ("title", "authors", "year", "abstract", "paper")},
        "warnings": ["Preprint: check its impact."] if arxiv else [],
        "suggestion": {"in_scope": verdict != "out-of-scope", "scope_reason": reason, "primary_category": THEME,
                       "subthemes": list(subthemes), "type": "research",
                       "tags": ["Floor Plan Reconstruction and Parametrization", "scan-to-BIM"], "xr": ["none"],
                       "lifecycle": ["operation"], "evidence": [{"label": SUB, "quote": "become BIM"}],
                       "dropped_quotes": 0} if classified else None,
        "venue": "arXiv preprint" if arxiv else "Automation in Construction", "note": "Accepted at CVPR" if arxiv else "",
        "preprint": bool(arxiv), "found_by": [{"source": "arxiv" if arxiv else "crossref", "query": "scan-to-BIM"}],
        "score": 9.0,
    }


ITEMS = [
    item("arxiv:2610.00001", HOSTILE, "match", arxiv="2610.00001"),
    item("doi:10.1000/m2", "Scan-to-BIM of rooms with graph networks", "match", doi="10.1000/m2"),
    item("doi:10.1000/m3", "Floor plans from point clouds by learning", "match", doi="10.1000/m3"),
    item("doi:10.1000/u1", "Scan-vs-BIM without an abstract", "unscreened", doi="10.1000/u1", abstract="",
         reason="no abstract in the indexes"),
    item("doi:10.1000/o1", "Heritage documentation by photogrammetry", "other-theme", doi="10.1000/o1",
         subthemes=("Digital Documentation and Archiving",), reason="in scope, but classified elsewhere"),
    item("doi:10.1000/x1", "Robot arms on construction sites", "out-of-scope", doi="10.1000/x1",
         reason="generic construction robotics"),
    item("doi:10.1000/f1", "Bridges inspected by drones", "off-request", doi="10.1000/f1", reason="about bridges, not rooms"),
]


def snapshot(state, items):
    return {
        "id": "job1", "state": state, "stage": "screen" if state == "running" else "done",
        "message": "Reading abstracts and classifying..." if state == "running" else "Finished.",
        "log": ["Window: 2026-06-01 to 2026-12-01", "arXiv: 3 for 'scan-to-BIM point clouds'"],
        "plan": {"queries": ["scan-to-BIM point clouds", "floor plan reconstruction"], "queries_by": "model",
                 "window": {"from": "2026-06-01", "to": "2026-12-01", "source": "prompt", "phrase": "last 6 months"},
                 "sources": ["arxiv", "crossref"], "use_model": True, "model": "stub"},
        "counts": {"found": 40, "known": 3, "candidates": 30, "budget": 40, "screened": len(items), "match": 3,
                   "other-theme": 1, "out-of-scope": 1, "off-request": 1, "unscreened": 1,
                   "not_screened": 24 if state == "done" else 0},
        "items": items, "error": "", "elapsed": 12.3,
        "request": {"prompt": "scan-to-BIM, last 6 months", "subthemes": [SUB]},
    }


def serve():
    """The editor's real server, in this process, with saving disabled for good measure."""
    import os
    os.chdir(REPO_ROOT)
    sys.path.insert(0, str(REPO_ROOT))
    from src import web_editor_server as server

    def refuse(*args, **kwargs):
        raise RuntimeError("verify_editor.py must never write the database")

    server.save_papers = refuse
    httpd = server.EditorServer(("127.0.0.1", 0), server.WebEditorHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def main() -> int:
    SHOTS.mkdir(exist_ok=True)
    httpd = serve()
    url = f"http://localhost:{httpd.server_address[1]}/"
    failures: list[str] = []
    problems: list[str] = []
    calls: dict[str, list] = {"start": [], "save": [], "save_headers": [], "propose": [], "thumbnail": [], "cancel": []}
    polls = {"n": 0}
    answers = {"save": None, "direct_updates_checkout": False}

    def check(ok, what):
        print(("  ok   " if ok else "  FAIL ") + what)
        if not ok:
            failures.append(what)

    def api(route):
        request = route.request
        path = request.url.split("localhost", 1)[1].split("/", 1)[1].split("?")[0]
        reply = lambda body, status=200: route.fulfill(status=status, content_type="application/json",  # noqa: E731
                                                       body=json.dumps(body))
        if path == "api/llm":
            return reply({"available": True, "model": "stub", "provider": "ollama", "url": "http://localhost"})
        if path == "api/bulk/start":
            calls["start"].append(request.post_data_json)
            polls["n"] = 0
            return reply(snapshot("running", []))
        if path == "api/bulk/status":
            polls["n"] += 1
            if not calls["start"]:
                return reply({"state": "none"})
            return reply(snapshot("running", ITEMS[:2]) if polls["n"] == 1 else snapshot("done", ITEMS))
        if path == "api/bulk/cancel":
            calls["cancel"].append(request.post_data_json)
            return reply(snapshot("cancelled", []))
        if path == "api/thumbnail":
            calls["thumbnail"].append((request.method, request.post_data_json))
            return reply({"thumbnail": "assets/thumbnails/abouagour2025resplan.jpg"})
        if path == "api/papers" and request.method == "POST":
            calls["save"].append(request.post_data_json)
            calls["save_headers"].append(request.headers)
            if answers["save"]:
                return reply(*answers["save"])
            return reply({"status": "ok", "message": "Saved 1 changed paper file(s) under data/papers/ and rebuilt the preview."})
        if path == "api/changes":
            return reply({"base": "origin/main", "branch": "main", "deleted": ["gone2020paper"], "papers": [
                {"id": "byron2026img", "title": HOSTILE, "status": "new"},
                {"id": "kerbl20233d", "title": "3D Gaussian Splatting <i>x</i>", "status": "edited"},
                {"id": "lee2026rooms", "title": "Already proposed", "status": "proposed"},
                {"id": "old2025paper", "title": "Changed on main meanwhile", "status": "stale"}]})
        if path == "api/propose":
            calls["propose"].append(request.post_data_json)
            if answers.get("propose"):
                return reply(*answers["propose"])
            body = request.post_data_json
            if body.get("direct"):
                return reply({"branch": "main", "files": ["data/papers/byron2026img.yaml"], "pushed": True,
                              "direct": True, "commit": "abc1234", "local": "Your local main is up to date with it.",
                              "checkout_updated": answers["direct_updates_checkout"]})
            return reply({"branch": "add/byron2026img", "files": [], "pushed": True, "pr_url": None})
        return route.continue_()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1500, "height": 950})
        page = context.new_page()
        dialogs: list[str] = []
        page.on("console", lambda m: problems.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: problems.append(f"pageerror: {e}"))
        page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
        page.on("response", lambda r: problems.append(f"HTTP {r.status}: {r.url}") if r.status >= 400 else None)
        context.on("page", lambda popup: popup.close())      # the "create the pull request" tab
        page.route("**/api/**", api)
        page.goto(url)
        page.wait_for_selector(".paper-item")
        total = int(page.inner_text("#paperCountNumber"))

        print("the dialog")
        page.click("#btnBulkImport")
        page.wait_for_selector("#bulkModal.open")
        check(page.evaluate("document.activeElement.id") == "bulkPrompt"
              and page.evaluate("document.querySelector('.workspace').inert && document.querySelector('header').inert"),
              "the dialog takes the focus, and the page behind it is out of reach")
        check(page.locator(".bulk-chip").count() == 15 and page.locator(".bulk-theme-name").count() == 6,
              "fifteen sub-themes under six themes")
        check(not page.is_visible("#btnBulkStop") and not page.is_visible("#bulkCustomDates"),
              "Stop and the custom dates stay hidden until they apply")
        page.click("#btnBulkStart")
        check(not calls["start"] and "Describe what to look for" in page.inner_text(".toast.error"),
              "an empty request is not sent")
        page.click(".bulk-theme-name >> nth=1")
        check(page.locator('.bulk-chip[aria-pressed="true"]').count() == 2, "a theme's name selects all of its sub-themes")
        page.click(".bulk-theme-name >> nth=1")
        page.click(f'.bulk-chip[data-subtheme="{SUB}"]')
        page.fill("#bulkPrompt", "scan-to-BIM, last 6 months")
        page.fill("#bulkMax", "7")
        page.uncheck('.bulk-source[value="openalex"]')
        page.select_option("#bulkWindow", "custom")
        check(page.is_visible("#bulkCustomDates"), "choosing 'between two dates' shows the date fields")
        page.select_option("#bulkWindow", "survey")
        page.click("#btnBulkStart")
        check(page.is_disabled("#btnBulkStart"), "Find papers cannot be pressed twice")
        page.focus("#bulkPrompt")
        page.keyboard.press("Control+Enter")
        page.wait_for_function("document.querySelectorAll('#bulkResults .bulk-card').length === 7", timeout=15000)
        check(len(calls["start"]) == 1, "nor started a second time from the keyboard")
        page.wait_for_function("document.getElementById('btnBulkStart').disabled === false", timeout=15000)
        sent = calls["start"][-1] if calls["start"] else {}
        check(sent.get("prompt") == "scan-to-BIM, last 6 months" and sent.get("subthemes") == [SUB]
              and sent.get("max_papers") == 7 and sent.get("sources") == ["arxiv", "crossref"]
              and sent.get("date_from") == "2025-12-25" and sent.get("queries") == [], f"the request is what was entered: {sent}")

        print("the results")
        groups = {g: page.locator(f"#bulkGroup-{g} .bulk-card").count()
                  for g in ("match", "unscreened", "other-theme", "out-of-scope")}
        groups["off-request"] = page.locator("#bulkGroup-off-request .bulk-card").count()
        check(groups == {"match": 3, "unscreened": 1, "other-theme": 1, "out-of-scope": 1, "off-request": 1},
              f"grouped by verdict: {groups}")
        check("set aside as not about the request" in page.inner_text("#bulkCounts")
              and "Nothing new fits" not in page.inner_text("#bulkStatus"), "the counts say what was set aside")
        check(page.locator("#bulkResults .bulk-card input:checked").count() == 3
              and page.locator("#bulkGroup-match .bulk-card input:checked").count() == 3, "only the fitting ones are ticked")
        check("3 of 7 selected" in page.inner_text("#bulkSelectionNote"), "the selection is counted")
        check(page.locator("#bulkResults img").count() == 0 and page.evaluate("window.__xss") is None
              and HOSTILE in page.inner_text("#bulkGroup-match"), "a hostile title is shown as text")
        check(page.get_attribute("#bulkGroup-match .bulk-card a", "href") == "https://arxiv.org/abs/2610.00001",
              "a title links to the paper")
        check("last 6 months" in page.inner_text("#bulkPlan") and page.locator("#bulkPlan code").count() == 2,
              "the plan shows the window and the queries")
        page.click("#bulkPlan button")
        check(page.input_value("#bulkQueries") == "scan-to-BIM point clouds\nfloor plan reconstruction",
              "'edit queries' copies them into the form")
        page.screenshot(path=str(SHOTS / "editor-bulk-results.png"))

        print("the review queue")
        page.click("#btnBulkAdd")
        page.wait_for_function("!document.getElementById('bulkModal').classList.contains('open')")
        check(page.inner_text("#queueCount") == "3" and page.locator(".paper-item:visible").count() == 3
              and page.locator(".verify-badge:visible").count() == 3, "three papers queued, and only they are listed")
        check(int(page.inner_text("#paperCountNumber")) == total + 3, "the total counts them")
        check(page.locator("#sidebarList img").count() == 0 and page.evaluate("window.__xss") is None,
              "the sidebar shows the hostile title as text")
        check(page.input_value("#pTitle") == HOSTILE and page.input_value("#pId") == "byron2026img", "the first one is open")
        check(page.locator(".category-picker-btn.active").inner_text().strip() == THEME
              and page.locator(".subtheme-box:checked").count() == 1 and page.locator(".tag-badge.active").count() == 2
              and page.input_value("#pType") == "research", "theme, sub-theme, type and tags are filled in")
        panel = page.inner_text("#reviewPanel")
        check("Found by bulk import via arXiv" in panel and "open the paper" in panel and "Preprint: check its impact." in panel
              and "3 left to verify" in panel, "the review panel says where it came from and what to check")
        check(page.locator("#reviewPanel img").count() == 0, "the review panel shows the hostile title as text")
        page.screenshot(path=str(SHOTS / "editor-review-queue.png"))
        page.click("#btnVerifyNext")
        check(page.input_value("#pId") == "byron2026scantobim" and page.inner_text("#queueCount") == "2",
              "'Checked, next' verifies and moves on")
        check(not calls["thumbnail"], "no cover is rendered before the paper is saved")
        page.click("#btnPropose")
        page.wait_for_selector("#shareModal.open")
        page.wait_for_function("document.querySelectorAll('#shareList input[type=checkbox]').length === 4")
        check("unsaved changes" in page.inner_text("#shareIntro") and page.is_disabled("#btnSharePr")
              and page.is_disabled("#btnShareDirect"), "nothing can be shared while a verification is unsaved")
        check(page.evaluate("document.activeElement.id") == "btnShareClose", "the share dialog takes the focus")
        page.keyboard.press("Escape")
        check(not page.is_visible("#shareModal") and page.evaluate("document.activeElement.id") == "btnPropose",
              "Escape closes it and gives the focus back")
        page.click("#btnDiscardImport")
        check("Discard" in dialogs[-1] and page.inner_text("#queueCount") == "1"
              and int(page.inner_text("#paperCountNumber")) == total + 2, "'Discard' asks, then drops the paper")
        page.click("#btnBulkImport")
        page.wait_for_selector("#bulkModal.open")
        states = page.locator("#bulkGroup-match .bulk-card-state").all_inner_texts()
        check(states.count("in the review queue") == 2 and page.locator("#bulkGroup-match .bulk-card input:disabled").count() == 2,
              "queued results cannot be added twice, and a discarded one can be added again")
        page.keyboard.press("Escape")
        check(not page.is_visible("#bulkModal") and not page.evaluate("document.querySelector('.workspace').inert"),
              "Escape closes the dialog and frees the page")
        page.uncheck("#queueOnly")
        page.click('.paper-item[data-id="kerbl20233d"]')
        with page.expect_download(timeout=5000) as download:
            page.click("#btnDownloadYaml")
        check(download.value.suggested_filename == "kerbl20233d.yaml" and page.input_value("#pId") == "kerbl20233d",
              "an ordinary paper can be downloaded while others wait in the queue")

        print("saving")
        page.click("#btnSave")
        page.wait_for_function("document.getElementById('loadingOverlay').style.display === 'none'")
        page.wait_for_timeout(400)
        saved = calls["save"][-1] if calls["save"] else []
        new = [p for p in saved if p["id"] == "byron2026img"]
        check("1 imported paper is not verified yet" in dialogs[-1], "saving with unverified imports asks first")
        check(len(saved) == total + 1 and len(new) == 1 and not any("_review" in p for p in saved)
              and not any(p["id"] == "byron2026floor" for p in saved), "only verified papers are sent, without editor state")
        check(bool(new) and new[0]["primary_category"] == THEME and new[0]["subthemes"] == [SUB]
              and new[0]["arxiv_id"] == "2610.00001" and new[0]["title"] == HOSTILE, "the saved paper carries its classification")
        check(calls["thumbnail"] == [("POST", {"id": "byron2026img", "url": "https://arxiv.org/pdf/2610.00001.pdf"})]
              and bool(new) and new[0]["thumbnail"] == "assets/thumbnails/abouagour2025resplan.jpg",
              "its cover is rendered as part of the save, under its final id")
        check(len(calls["save_headers"][-1].get("x-database-version", "")) == 20,
              "the save says which copy of the database it is based on")
        check(page.inner_text("#queueCount") == "1" and page.locator("#sidebarList .verify-badge").count() == 1,
              "the unverified one is still queued after the save")

        print("sharing")
        page.click("#btnPropose")
        page.wait_for_selector("#shareModal.open")
        page.wait_for_function("document.querySelectorAll('#shareList input[type=checkbox]').length === 4")
        ticked = page.locator("#shareList input[type=checkbox]:checked").evaluate_all("boxes => boxes.map(b => b.value)")
        check(ticked == ["byron2026img", "kerbl20233d"] and page.locator("#shareList i").count() == 0
              and page.locator("#shareList img").count() == 0,
              "new papers and the open paper's edit are ticked; titles are text")
        page.uncheck('#shareList input[value="kerbl20233d"]')
        check(not page.is_checked('#shareList input[value="lee2026rooms"]') and page.is_disabled('#shareList input[value="old2025paper"]')
              and "in a pull request" in page.inner_text("#shareList") and "behind main" in page.inner_text("#shareList"),
              "a paper already proposed is not ticked again, and one main has moved on for cannot be")
        intro = page.inner_text("#shareIntro")
        check("still waiting to be verified" in intro and "deleted or renamed" in intro and "unsaved" not in intro,
              "the dialog says what is not included")
        check(page.input_value('#shareList input[type=text]') == "buildings and AI", "the model's scope note is shown")
        page.fill('#shareList input[type=text]', "Reconstructs rooms as BIM from scans")
        page.click("#btnSharePr")
        page.wait_for_function("!document.getElementById('shareResult').hidden")
        asked = calls["propose"][-1]
        check(asked["ids"] == ["byron2026img"] and asked["direct"] is False, "a pull request is asked for the ticked papers")
        check(asked["ai_assisted"] is True and asked["notes"] == {"byron2026img": "Reconstructs rooms as BIM from scans"},
              "it says a model helped, and carries the note as the contributor reworded it")
        check(not page.is_checked('#shareList input[value="kerbl20233d"]'),
              "a paper that was unticked stays unticked when the list is rebuilt")
        page.check('#shareList input[value="kerbl20233d"]')
        answers["direct_updates_checkout"] = True
        page.click("#btnShareDirect")
        page.wait_for_function("document.getElementById('shareResult').textContent.includes('abc1234')")
        check("straight to main" in dialogs[-1] and calls["propose"][-1]["direct"] is True
              and calls["propose"][-1]["ids"] == ["byron2026img", "kerbl20233d"], "a direct commit asks first and says so")
        check("up to date" in page.inner_text("#shareResult"), "the outcome is shown")
        page.wait_for_function("[...document.querySelectorAll('.toast')].some(t => t.textContent.includes('updated from main'))")
        check(page.inner_text("#queueCount") == "1", "after the checkout moved, the papers are reloaded and the queue is kept")
        page.screenshot(path=str(SHOTS / "editor-share.png"))
        page.keyboard.press("Escape")

        print("a direct commit that is refused after the checkout moved")
        answers["propose"] = ({"error": "not pushed: main with these papers would not pass the check.", "checkout_updated": True}, 422)
        before = len(problems)
        page.click("#btnPropose")
        page.wait_for_function("document.querySelectorAll('#shareList input[type=checkbox]').length === 4")
        page.click("#btnShareDirect")
        page.wait_for_function("document.getElementById('shareResult').textContent.includes('not pushed')")
        check(page.locator(".toast").all_inner_texts().count("Your checkout was updated from main, and the editor reloaded the papers.") >= 1
              and "error" in page.get_attribute("#shareResult", "class"), "the page reloads its papers although nothing was pushed")
        answers["propose"] = None
        del problems[before:]
        page.keyboard.press("Escape")

        print("a save the server refuses")
        answers["save"] = ({"status": "stale", "error": "The paper files changed on disk since this page loaded them."}, 409)
        before = len(problems)
        page.click("#btnSave")
        page.wait_for_function("document.getElementById('loadingOverlay').style.display === 'none'")
        check(any("Not saved: The paper files changed on disk" in t for t in page.locator(".toast.error").all_inner_texts()),
              "the reason is shown, not just that it failed")
        answers["save"] = None
        del problems[before:]           # the refusal itself is what this step asked for

        print("after a reload")
        page.evaluate("window.onbeforeunload = null; isDirty = false")
        page.reload()
        page.wait_for_selector(".paper-item")
        check(page.is_hidden("#queueBar"), "an unverified import does not survive a reload")
        page.click("#btnBulkImport")
        page.wait_for_function("document.querySelectorAll('#bulkResults .bulk-card').length === 7")
        check(page.input_value("#bulkPrompt") == "scan-to-BIM, last 6 months"
              and page.locator('.bulk-chip[aria-pressed="true"]').count() == 1, "the last search and its request are found again")
        browser.close()

    httpd.shutdown()
    check(not problems, f"no console errors or exceptions: {problems}")
    print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'All editor checks passed'}; screenshots in {SHOTS.relative_to(REPO_ROOT)}/")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
