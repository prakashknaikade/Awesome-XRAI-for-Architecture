import http.server
import json
import re
import socketserver
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from datetime import datetime
from pathlib import Path
from src.arxiv_integration import ArxivIntegration
from src.database import ID_RE, DatabaseError, database_version, derive_id, load_papers, now_stamp, save_papers
from src.fix_date import YAMLUpdater

# The generated site lives here (build output, not committed). The editor
# serves it so a save can be previewed exactly as it will be published.
SITE_DIR = "_site"

# Served from the repository itself rather than from the last build: a
# thumbnail rendered a moment ago has to show up before the next save.
SOURCE_ASSET_DIRS = ("assets", "readme_assets")

# Sent to the browser alongside a fetched paper; never part of the database.
TRANSIENT_KEYS = ("bibtex_source", "thumbnail_error", "_review")

# Requests are served on threads, so a bulk import can be polled (and a
# thumbnail rendered) while something slow runs. Everything that writes the
# database or drives git takes this lock, so two of those never interleave.
WRITE_LOCK = threading.Lock()
WRITE_PATHS = ("/api/papers", "/api/propose")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")

CONTENT_TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    # Thumbnails are WebP now and the fallback is an SVG; without these the
    # editor's previews silently 404.
    ".webp": "image/webp", ".svg": "image/svg+xml", ".gif": "image/gif",
    ".css": "text/css", ".js": "application/javascript", ".json": "application/json",
    ".html": "text/html; charset=utf-8", ".xml": "application/xml", ".txt": "text/plain",
    ".bib": "text/plain; charset=utf-8", ".ico": "image/x-icon",
}


def guess_content_type(path):
    return CONTENT_TYPES.get(Path(path).suffix.lower(), "application/octet-stream")


def build_thumbnail(paper_id, pdf_url):
    """Render the first page of the paper's PDF into assets/thumbnails/.

    The web editor used to set a thumbnail *path* without ever creating the
    file, so every paper added through it fell back to the placeholder. The
    renderer already existed -- it was just wired only into the desktop editor.

    Returns (relative_path, error). Never raises: a missing thumbnail is a
    cosmetic problem and must not fail the fetch that triggered it.
    """
    if not paper_id or not pdf_url:
        return None, "no paper URL to render"
    try:
        from src.components.thumbnail import ThumbnailGenerator
    except Exception as exc:
        return None, f"thumbnail support unavailable ({exc})"

    try:
        generator = ThumbnailGenerator()
        pdf = generator.download_pdf(pdf_url)
        if not pdf[:5].startswith(b"%PDF"):
            return None, "that URL did not return a PDF"
        if not generator.create_thumbnail(pdf, paper_id):
            return None, "could not render the first page"
    except Exception as exc:
        # Poppler missing, paywalled PDF, network error -- all non-fatal.
        return None, str(exc)

    rel = f"assets/thumbnails/{paper_id}.jpg"

    # Produce the WebP the site actually serves, so the new thumbnail shows up
    # without waiting for the next full build.
    try:
        subprocess.run([sys.executable, "src/optimize_images.py"],
                       capture_output=True, check=False)
    except Exception:
        pass

    return rel, None



def normalize_title(title):
    if not title:
        return ""
    return re.sub(r'[^a-z0-9]', '', title.lower())

def normalize_url(url):
    if not url:
        return ""
    url = url.lower().strip()
    url = re.sub(r'^https?://', '', url)
    url = re.sub(r'^www\.', '', url)
    url = url.rstrip('/')
    if url.endswith('.pdf'):
        url = url[:-4]
    return url

def is_hex_id(pid):
    return bool(re.match(r'^[0-9a-f]{8}$', pid.lower())) if pid else False

def parse_date(date_str):
    if not date_str:
        return None
    try:
        return datetime.fromisoformat(date_str.replace('Z', '+00:00'))
    except Exception:
        pass
    try:
        return datetime(int(date_str[:4]), 1, 1)
    except Exception:
        return None

def derive_paper_id(entry, taken):
    """lastname + year + first title word, matching arXiv-imported ids.

    The editor derives this live, but a paper can still arrive with the
    throwaway "new_paper_<random>" id the UI starts from -- and that id becomes
    the file name, the BibTeX key and the paper's page URL, so it must never be
    persisted.
    """
    return derive_id(entry, taken)


def rekey_bibtex(bibtex, new_key):
    """Point an existing citation at a renamed paper."""
    if not str(bibtex or '').strip():
        return bibtex
    return re.sub(r'^(@\w+\s*\{\s*)[^,]+,',
                  lambda m: m.group(1) + new_key + ',', bibtex.strip(), count=1)


def normalize_ids(papers):
    """Replace any placeholder id, keeping the citation key in step."""
    taken = {p.get('id') for p in papers if not str(p.get('id', '')).startswith('new_paper_')}
    renamed = []
    for entry in papers:
        pid = str(entry.get('id') or '')
        if not pid.startswith('new_paper_'):
            continue
        new_id = derive_paper_id(entry, taken)
        if not new_id:
            continue
        entry['id'] = new_id
        taken.add(new_id)
        if entry.get('bibtex'):
            entry['bibtex'] = rekey_bibtex(entry['bibtex'], new_id)
        thumb = str(entry.get('thumbnail') or '')
        if not thumb or 'new_paper_' in thumb:
            entry['thumbnail'] = f"assets/thumbnails/{new_id}.jpg"
        renamed.append((pid, new_id))
    return renamed


def merge_papers(papers):
    if not papers:
        return None
    papers = sorted(papers, key=lambda p: (0 if not is_hex_id(p.get('id', '')) else 1, p.get('id', '')))
    merged = dict(papers[0])
    for other in papers[1:]:
        if is_hex_id(merged.get('id', '')) and not is_hex_id(other.get('id', '')):
            merged['id'] = other['id']
        for field in ['title', 'authors', 'year', 'abstract', 'primary_category', 'project_page',
                      'paper', 'code', 'video', 'thumbnail', 'date_source', 'bibtex']:
            val_m = merged.get(field)
            val_o = other.get(field)
            str_m = str(val_m).strip() if val_m is not None else ""
            str_o = str(val_o).strip() if val_o is not None else ""
            if (not str_m or str_m == 'null' or str_m == 'None') and (str_o and str_o != 'null' and str_o != 'None'):
                merged[field] = other[field]
            elif str_o and len(str_o) > len(str_m) and str_m != 'null':
                merged[field] = other[field]
        
        tags_m = set(merged.get('tags', []) or [])
        tags_o = set(other.get('tags', []) or [])
        merged['tags'] = sorted(list(tags_m.union(tags_o)))
        
        date_m = parse_date(merged.get('added_date'))
        date_o = parse_date(other.get('added_date'))
        if date_m and date_o:
            if date_o < date_m:
                merged['added_date'] = other['added_date']
        elif date_o:
            merged['added_date'] = other['added_date']
            
        pub_m = parse_date(merged.get('publication_date'))
        pub_o = parse_date(other.get('publication_date'))
        if pub_m and pub_o:
            if pub_o < pub_m:
                merged['publication_date'] = other['publication_date']
        elif pub_o:
            merged['publication_date'] = other['publication_date']
    return merged

def deduplicate_papers(papers_list):
    if not papers_list:
        return []
    parent = list(range(len(papers_list)))
    
    def find(i):
        if parent[i] == i:
            return i
        parent[i] = find(parent[i])
        return parent[i]
        
    def union(i, j):
        root_i = find(i)
        root_j = find(j)
        if root_i != root_j:
            parent[root_i] = root_j

    id_map = {}
    title_map = {}
    url_map = {}

    for idx, entry in enumerate(papers_list):
        pid = (entry.get('id') or "").strip().lower()
        title = normalize_title(entry.get('title'))
        paper_url = normalize_url(entry.get('paper'))

        if pid:
            if pid in id_map:
                union(idx, id_map[pid])
            else:
                id_map[pid] = idx
        if title:
            if title in title_map:
                union(idx, title_map[title])
            else:
                title_map[title] = idx
        if paper_url:
            if paper_url in url_map:
                union(idx, url_map[paper_url])
            else:
                url_map[paper_url] = idx

    from collections import defaultdict
    groups = defaultdict(list)
    for idx, entry in enumerate(papers_list):
        root = find(idx)
        groups[root].append(entry)

    deduped_data = []
    for root, group_entries in groups.items():
        if len(group_entries) > 1:
            merged = merge_papers(group_entries)
            deduped_data.append(merged)
        else:
            deduped_data.append(group_entries[0])
    return deduped_data

class WebEditorHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Silence default terminal logs to keep output clean, unless warning/error
        pass

    def send_json(self, data, status_code=200, headers=None):
        # No Access-Control-Allow-Origin: the editor's page is same-origin, and
        # no other site should be able to read what this server answers.
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(json.dumps(data, default=str).encode("utf-8"))

    def send_file(self, filepath, content_type):
        try:
            with open(filepath, "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except Exception as e:
            self.send_error(404, f"File not found: {e}")

    def read_json(self, limit=10 * 1024 * 1024):
        length = int(self.headers.get("Content-Length", 0))
        if length > limit:
            raise ValueError("request too large")
        data = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        return data

    def do_GET(self):
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path
        query = urllib.parse.parse_qs(parsed_url.query)

        # The editor itself
        if path == "/" or path == "/editor.html":
            self.send_file("src/templates/editor.html", "text/html")
            return

        if path.startswith("/api/") and not self.own_page_read():
            self.send_json({"error": "This request did not come from the editor's own page."}, 403)
            return

        # API Endpoints
        elif path == "/api/taxonomy":
            # The editor builds its tag picker and category list from this, so
            # it can no longer drift from what the validator accepts.
            try:
                sys.path.insert(0, str(Path(__file__).resolve().parent))
                from taxonomy import picker_groups, PRIMARY_CATEGORIES, SUBTHEMES, PAPER_TYPES
                self.send_json({"groups": picker_groups(),
                                "categories": list(PRIMARY_CATEGORIES),
                                "subthemes": SUBTHEMES,
                                "types": PAPER_TYPES})
            except Exception as e:
                self.send_json({"error": f"Failed to load taxonomy: {e}"}, 500)
            return

        elif path == "/api/papers":
            # The whole database, one object per file under data/papers/
            try:
                self.send_json(load_papers(), headers={"X-Database-Version": database_version()})
            except DatabaseError as e:
                self.send_json({"error": f"The database has a broken file:\n{e}"}, 500)
            except Exception as e:
                self.send_json({"error": f"Failed to load papers: {str(e)}"}, 500)
            return

        elif path == "/api/llm":
            from src.llm import status
            self.send_json(status())
            return

        elif path == "/api/bulk/status":
            # Progress and results of a bulk import: the one asked for, or the
            # latest, so a reloaded page finds its results again.
            from src import bulk_import
            job = bulk_import.get_job((query.get("id") or [""])[0].strip())
            self.send_json(job.snapshot() if job else {"state": "none"})
            return

        elif path == "/api/bulk/saved":
            # Earlier results, kept on disk: searches, and candidate folders queued with `xrai.py queue`.
            from src import bulk_import
            self.send_json({"results": bulk_import.saved_results()})
            return

        elif path == "/api/changes":
            # Paper files this checkout adds or edits relative to main: what a
            # pull request (or a direct commit) could carry.
            try:
                from src.propose import pending_changes
                self.send_json(pending_changes())
            except Exception as exc:
                self.send_json({"error": f"Could not compare with main: {exc}"}, 500)
            return

        elif path == "/api/arxiv":
            # Fetch details from arXiv API
            q_list = query.get("q", [])
            if not q_list:
                self.send_json({"error": "Missing query parameter 'q'"}, 400)
                return
            
            q_val = q_list[0]
            try:
                arxiv_integration = ArxivIntegration()
                entry = arxiv_integration.get_paper(q_val)
                if entry:
                    # Enrich with publication date
                    arxiv_id = arxiv_integration.extract_arxiv_id(q_val)
                    if arxiv_id:
                        import arxiv as arxiv_lib
                        client = arxiv_lib.Client()
                        search = arxiv_lib.Search(id_list=[arxiv_id], max_results=1)
                        results = list(client.results(search))
                        if results:
                            entry["publication_date"] = results[0].published.isoformat()
                            entry["date_source"] = "arxiv"
                            
                    entry.setdefault("added_date", now_stamp())

                    # Resolve the citation now rather than at save time, so the
                    # BibTeX field is filled in the moment the fetch returns.
                    try:
                        from src.bibtex_sync import resolve_single
                        bibtex, source = resolve_single(entry)
                        entry["bibtex"] = bibtex
                        entry["bibtex_source"] = source
                    except Exception as exc:
                        # Never fail the fetch over this; save-time sync is the backstop.
                        print(f"Could not resolve BibTeX for {entry.get('id')}: {exc}")

                    # Render the cover thumbnail now, so it is visible in the
                    # editor immediately rather than never.
                    thumb, thumb_error = build_thumbnail(entry.get("id"), entry.get("paper"))
                    if thumb:
                        entry["thumbnail"] = thumb
                        print(f"Thumbnail: {thumb}")
                    elif thumb_error:
                        entry["thumbnail_error"] = thumb_error
                        print(f"Thumbnail skipped for {entry.get('id')}: {thumb_error}")

                    self.send_json(entry)
                else:
                    self.send_json({"error": "No paper found on arXiv"}, 404)
            except Exception as e:
                self.send_json({"error": f"arXiv API error: {str(e)}"}, 500)
            return

        # Anything else: the generated site, so it can be previewed through
        # this server exactly as it will be published.
        self.serve_static(path)

    def serve_static(self, path):
        """Serve a file of the built site (or a source asset)."""
        rel = urllib.parse.unquote(path).lstrip("/")
        if not rel:
            rel = "index.html"

        repo = Path.cwd().resolve()
        site = (repo / SITE_DIR).resolve()

        # Only two places are ever read from: the build output, and the asset
        # directories. Source, tooling and VCS internals are unreachable by
        # construction rather than by a list of things to block.
        # Each candidate is confined to its own root, so "assets/../src/x.py"
        # cannot climb out of assets/ into the rest of the repository.
        candidates = []
        top = rel.split("/", 1)[0]
        if top in SOURCE_ASSET_DIRS:
            candidates.append(((repo / top).resolve(), (repo / rel).resolve()))
        candidates.append((site, (site / rel).resolve()))

        target = None
        for root, candidate in candidates:
            if not candidate.is_relative_to(root):
                self.send_error(403, "Forbidden")
                return
            if candidate.is_dir():
                candidate = candidate / "index.html"
            if candidate.is_file():
                target = candidate
                break

        if target is None:
            if not (site / "index.html").is_file():
                self.send_error(404, "The site has not been built yet. Run: python build.py "
                                     "(or press Save in the editor)")
                return
            # Mirror GitHub Pages: unknown paths get the generated 404 page.
            notfound = site / "404.html"
            if notfound.is_file() and not rel.endswith((".json", ".xml", ".css", ".js")):
                try:
                    body = notfound.read_bytes()
                except OSError:
                    self.send_error(404, "Page not found")
                    return
                self.send_response(404)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_error(404, f"Not found: /{rel}")
            return

        self.send_file(str(target), guess_content_type(str(target)))

    def host_parts(self):
        """(host name, port) of the Host header; ('', None) when it is missing or malformed."""
        try:
            parsed = urllib.parse.urlsplit("//" + (self.headers.get("Host") or "").strip().lower())
            return (parsed.hostname or ""), parsed.port
        except ValueError:
            return "", None

    def own_page_read(self):
        """May this GET read the API? Only under a loopback name, and not from another site's page.

        A page elsewhere can make the browser send a GET here (an <img>, a
        fetch); browsers label such requests cross-site. A foreign Host name
        for this address is DNS rebinding.
        """
        if self.host_parts()[0] not in LOCAL_HOSTS:
            return False
        return (self.headers.get("Sec-Fetch-Site") or "same-origin").lower() in ("same-origin", "none")

    def trusted_origin(self):
        """Is this request from the editor's own page (or from no browser at all)?

        The server listens on loopback only, but any web page open in the same
        browser can still send requests to it. Everything behind POST writes
        files, drives git, fetches from the web or spends model time, so a
        request that names another site as its origin -- or reaches this server
        under a foreign host name -- is refused. The origin is compared with
        the address the browser itself used (the Host header), so the editor
        still works through a forwarded port.
        """
        hostname, port = self.host_parts()
        if hostname not in LOCAL_HOSTS:
            return False
        origin = self.headers.get("Origin")
        if origin is None:
            return True     # not a browser: curl, a script, the tests
        try:
            parsed = urllib.parse.urlsplit(origin)
            origin_port = parsed.port
        except ValueError:
            return False
        return parsed.scheme == "http" and (parsed.hostname or "") in LOCAL_HOSTS and origin_port == port

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if not self.trusted_origin():
            self.send_json({"error": "This request did not come from the editor's own page."}, 403)
            return
        if path in WRITE_PATHS:
            with WRITE_LOCK:
                self.handle_post(path)
        else:
            self.handle_post(path)

    def handle_post(self, path):
        if path == "/api/bulk/start":
            # Bulk smart import: a request in words (plus sub-themes and a
            # publication window) in; a background job that searches the
            # scholarly indexes and screens what it finds. Writes nothing.
            try:
                payload = self.read_json()
                from src import bulk_import
                strings = lambda v: [str(x)[:300] for x in v][:40] if isinstance(v, list) else []  # noqa: E731
                try:
                    job = bulk_import.start_job({
                        "prompt": str(payload.get("prompt") or "")[:2000],
                        "themes": strings(payload.get("themes")),
                        "subthemes": strings(payload.get("subthemes")),
                        "date_from": str(payload.get("date_from") or "")[:10],
                        "date_to": str(payload.get("date_to") or "")[:10],
                        "max_papers": payload.get("max_papers") or bulk_import.DEFAULT_MAX_PAPERS,
                        "sources": strings(payload.get("sources")),
                        "queries": strings(payload.get("queries")),
                    })
                except bulk_import.BulkError as exc:
                    self.send_json({"error": str(exc)}, 409)
                    return
                self.send_json(job.snapshot())
            except ValueError as exc:
                self.send_json({"error": str(exc)}, 400)
            except Exception as exc:
                self.send_json({"error": f"Could not start the bulk import: {exc}"}, 500)
            return

        if path == "/api/thumbnail":
            # Render a paper's cover from its PDF. A POST, because it downloads
            # from the web and writes a file; the id becomes the file name, so
            # it has to be a real id and nothing else.
            try:
                payload = self.read_json()
            except ValueError as exc:
                self.send_json({"error": str(exc)}, 400)
                return
            pid, url = str(payload.get("id") or "").strip(), str(payload.get("url") or "").strip()
            if not ID_RE.fullmatch(pid):
                self.send_json({"error": "The paper has no id yet: fill in authors, year and title first."}, 400)
                return
            if not re.match(r"https?://\S+$", url):
                self.send_json({"error": "The paper URL must be a single http(s) link."}, 400)
                return
            thumb, error = build_thumbnail(pid, url)
            if thumb:
                self.send_json({"thumbnail": thumb})
            else:
                self.send_json({"error": error or "could not build a thumbnail"}, 422)
            return

        if path == "/api/bulk/cancel":
            try:
                payload = self.read_json()
                from src import bulk_import
                job = bulk_import.get_job(str(payload.get("id") or ""))
                if job:
                    job.cancel()
                self.send_json(job.snapshot() if job else {"state": "none"})
            except ValueError as exc:
                self.send_json({"error": str(exc)}, 400)
            return

        if path == "/api/ingest":
            # Smart import: a URL / DOI / arXiv id, or a PDF (base64), in;
            # a draft entry with per-field provenance and a classification
            # suggestion out. Writes nothing to the database.
            from src.ingest import IngestError, ingest
            try:
                payload = self.read_json(limit=60 * 1024 * 1024)
                pdf = None
                if payload.get("pdf_base64"):
                    import base64
                    pdf = base64.b64decode(payload["pdf_base64"])
                result = ingest(str(payload.get("source") or ""), pdf, classify=bool(payload.get("classify", True)))
                entry = result["entry"]
                if result["duplicates"]:
                    # Already in the database: the editor opens the existing
                    # entry, so render and resolve nothing for this one.
                    self.send_json(result)
                    return
                try:
                    from src.bibtex_sync import resolve_single
                    entry["bibtex"], _ = resolve_single(entry)
                except Exception as exc:
                    result["warnings"].append(f"Citation not resolved yet (it will be on save): {exc}")
                if entry.get("id") and entry.get("paper", "").lower().endswith(".pdf"):
                    thumb, _err = build_thumbnail(entry["id"], entry["paper"])
                    if thumb:
                        entry["thumbnail"] = thumb
                self.send_json(result)
            except IngestError as exc:
                self.send_json({"error": str(exc)}, 422)
            except ValueError as exc:
                self.send_json({"error": str(exc)}, 400)
            except Exception as exc:
                print(f"ingest failed: {exc}")
                self.send_json({"error": f"Import failed: {exc}"}, 500)
            return

        if path == "/api/propose":
            # Branch + commit (+ push + PR) for saved papers, in a separate
            # worktree; the checkout the editor runs in is left alone. With
            # "direct", the commit is validated and pushed to main instead,
            # which GitHub only accepts from a maintainer.
            try:
                payload = self.read_json()
                ids = [str(i) for i in payload.get("ids") or []]
                if not ids:
                    self.send_json({"error": "no paper ids given"}, 400)
                    return
                notes = payload.get("notes") if isinstance(payload.get("notes"), dict) else {}
                from src.propose import ProposeError, propose
                try:
                    self.send_json(propose(ids, ai_assisted=bool(payload.get("ai_assisted", True)),
                                           notes=notes, direct=bool(payload.get("direct"))))
                except ProposeError as exc:
                    # Even a refusal may have moved the checkout forward first; the page has to know.
                    self.send_json({"error": str(exc),
                                    "checkout_updated": bool(getattr(exc, "checkout_updated", False))}, 422)
            except Exception as exc:
                self.send_json({"error": f"Could not prepare the pull request: {exc}"}, 500)
            return

        if path == "/api/papers":
            # Read content length
            content_length = int(self.headers.get('Content-Length', 0))
            post_data = self.rfile.read(content_length)
            
            try:
                # Saving makes data/papers/ match the page's copy. If the files
                # changed since the page loaded them (a git pull, a build,
                # another tab), that copy is older, and writing it would delete
                # and revert what arrived in between.
                loaded = self.headers.get("X-Database-Version")
                if loaded and loaded != database_version():
                    self.send_json({"status": "stale", "error": (
                        "The paper files changed on disk since this page loaded them (a git pull, a build, or "
                        "another tab). Nothing was saved, so nothing newer was overwritten. Reload the page and "
                        "redo your unsaved edits; a search made with Bulk smart import can be opened again from "
                        "its dialog.")}, 409)
                    return
                papers_list = json.loads(post_data.decode('utf-8'))
                if not isinstance(papers_list, list) or not papers_list:
                    # Saving makes data/papers/ match the payload, so an empty
                    # one would delete the whole database.
                    self.send_json({"error": "Refusing to save an empty database."}, 400)
                    return
                for entry in papers_list:
                    for key in TRANSIENT_KEYS:
                        entry.pop(key, None)

                # Before anything else: a placeholder id must never be persisted.
                for old_id, new_id in normalize_ids(papers_list):
                    print(f"Assigned id: {old_id} -> {new_id}")

                papers_list = deduplicate_papers(papers_list)
                
                # Format dates and validate each entry
                updater = YAMLUpdater()
                for entry in papers_list:
                    # Ensure added_date is set
                    if not entry.get("added_date"):
                        entry["added_date"] = now_stamp()
                    # Ensure publication_date is set
                    if not entry.get("publication_date"):
                        updated_entry, ok = updater.process_paper(entry)
                        if ok:
                            entry.update(updated_entry)

                # Sub-themes and type default from the tags; a value set in the
                # form is kept as it is.
                from src.fill_derived import fill
                for entry in papers_list:
                    fill(entry)

                # One file per paper. Only entries that actually changed are
                # rewritten, so the resulting diff is as small as the edit.
                saved = save_papers(papers_list)
                print(f"Saved: {len(saved['written'])} file(s) written, "
                      f"{len(saved['removed'])} removed")

                warnings = []

                # Fill in citations for anything new. Every entry needs a bibtex
                # field -- validate_yaml.py enforces it and CI fails without it --
                # so resolve them here rather than letting the contributor find
                # out when their pull request goes red.
                print("Resolving BibTeX entries...")
                missing = [p for p in papers_list if not str(p.get("bibtex") or "").strip()]
                if missing:
                    print(f"  {len(missing)} paper(s) need a citation")
                    # Not `saved`: reusing that name here used to break the
                    # count below whenever a citation had to be resolved.
                    synced = subprocess.run(
                        [sys.executable, "src/bibtex_sync.py"],
                        capture_output=True, text=True
                    )
                    print(synced.stdout.strip() or synced.stderr.strip())
                    if synced.returncode != 0:
                        warnings.append("Some BibTeX entries could not be resolved. "
                                        "Run: python src/bibtex_sync.py")
                else:
                    print("  all entries already have one")

                # Gate on the same checks CI runs, so problems surface here.
                print("Validating database...")
                check = subprocess.run(
                    [sys.executable, "src/validate_yaml.py"],
                    capture_output=True, text=True
                )
                print(check.stdout.strip() or check.stderr.strip())
                if check.returncode != 0:
                    # Saved, but not publishable -- say so instead of reporting success.
                    self.send_json({
                        "status": "invalid",
                        "message": "Saved, but the database did not pass validation.",
                        "details": (check.stdout or check.stderr).strip().splitlines()[:20],
                    })
                    return

                # Optimize any newly added thumbnails to WebP
                print("Optimizing thumbnails...")
                subprocess.run([sys.executable, "src/optimize_images.py"], check=False)

                # Rebuild the preview. This is build output: nothing generated
                # is committed, so a save only ever changes files under data/.
                print("Regenerating site preview...")
                subprocess.run(
                    [sys.executable, "src/generate.py", "--out", SITE_DIR],
                    check=True
                )

                changed = len(saved['written']) + len(saved['removed'])
                message = (f"Saved {changed} changed paper file(s) under data/papers/ "
                           f"and rebuilt the preview.")
                if warnings:
                    message += " " + " ".join(warnings)
                self.send_json({"status": "ok", "message": message})
            except Exception as e:
                print(f"Error saving database: {e}")
                self.send_json({"error": f"Failed to save database: {str(e)}"}, 500)
            return

        self.send_error(404, "Endpoint not found")


class EditorServer(socketserver.ThreadingTCPServer):
    """One thread per request; none of them keeps the process alive at exit."""
    daemon_threads = True

    def handle_error(self, request, client_address):
        # A tab closed, or reloaded, in the middle of a response is not an error worth a traceback.
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)


def start_server(port=8000):
    handler = WebEditorHandler
    
    # Try finding a free port if port 8000 is occupied
    max_attempts = 10
    current_port = port
    
    for attempt in range(max_attempts):
        try:
            # Bound to loopback only. This server writes the database, runs
            # subprocesses and serves files from the repository, so it has no
            # business being reachable from the rest of the network.
            with EditorServer(("127.0.0.1", current_port), handler) as httpd:
                print(f"\n=========================================")
                print(f"  XRAI4AEC Web Database Editor is running  ")
                print(f"  Url: http://localhost:{current_port}     ")
                print(f"=========================================\n")
                
                # Automatically open in default browser
                webbrowser.open(f"http://localhost:{current_port}")
                
                print("Press Ctrl+C to stop the server.")
                httpd.serve_forever()
                break
        except OSError as e:
            if attempt < max_attempts - 1:
                print(f"Port {current_port} is busy. Trying port {current_port + 1}...")
                current_port += 1
            else:
                raise e


if __name__ == "__main__":
    start_server()
