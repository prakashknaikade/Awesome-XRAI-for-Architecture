#!/usr/bin/env python3
"""MCP server for the XRAI4AEC paper database (stdio transport).

    python src/mcp_server.py

Registered for Claude Code in .mcp.json at the repository root; any MCP client
can start it the same way. It needs nothing beyond the repository's own
requirements: the protocol (newline-delimited JSON-RPC 2.0 over stdin/stdout)
is implemented here directly rather than through an SDK.

Every tool is read-only. `check_entry` validates a proposed entry and returns
the file it would become, but writing that file -- and opening a pull request
-- is left to the agent's normal file tools, under the user's eye.
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import query  # noqa: E402
from taxonomy import PAPER_TYPES, PRIMARY_CATEGORIES, SUBTHEME_NAMES  # noqa: E402

SERVER_INFO = {"name": "xrai4aec", "version": "1.0.0"}
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")

INSTRUCTIONS = (
    "The XRAI4AEC database: research on XR + AI for architecture, engineering and construction, "
    "organised by the six themes and fifteen sub-themes of the XRAI4AEC survey. "
    "To add a paper: check_duplicate first, then draft_entry (facts from arXiv/Crossref, gaps from OpenAlex/Semantic Scholar/Elsevier), choose "
    "theme, sub-themes, tags and type with list_taxonomy, run check_entry until it is valid, write "
    "the returned YAML to the returned path, and run `python build.py --check`. "
    "Read SCOPE.md before deciding a paper belongs here."
)

TOOLS = [
    {
        "name": "search_papers",
        "description": "Search the database. Every word of `query` must appear in the title, authors, "
                       "abstract or tags. Filters narrow further. Returns summaries; use get_paper for details.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Words to match; may be empty when filtering."},
                "theme": {"enum": PRIMARY_CATEGORIES},
                "subtheme": {"enum": SUBTHEME_NAMES},
                "tag": {"type": "string"},
                "type": {"enum": PAPER_TYPES},
                "year": {"type": "string", "pattern": r"^\d{4}$"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 300, "default": 20},
            },
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "get_paper",
        "description": "One paper's full entry (abstract, links, BibTeX, classification) by id or former id.",
        "inputSchema": {"type": "object", "required": ["id"], "properties": {"id": {"type": "string"}}},
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "list_taxonomy",
        "description": "The allowed themes, sub-themes (with survey section and flags), paper types and tags. "
                       "Every classification must use these values exactly.",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "check_duplicate",
        "description": "Is a paper already in the database? Give any of title, DOI, arXiv id or URL. "
                       "Returns the matching entries and why they match; an empty list means not present.",
        "inputSchema": {
            "type": "object",
            "properties": {"title": {"type": "string"}, "doi": {"type": "string"},
                           "arxiv_id": {"type": "string"}, "url": {"type": "string"}},
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "draft_entry",
        "description": "Fetch a paper's facts (title, authors, year, abstract, links, ids) from arXiv or "
                       "Crossref and return a new entry with an unused id and the classification left blank. "
                       "Writes nothing.",
        "inputSchema": {
            "type": "object", "required": ["source"],
            "properties": {"source": {"type": "string", "description": "arXiv id or URL, or DOI or DOI URL."}},
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "check_entry",
        "description": "Validate a proposed entry (as an object) exactly as CI would, including the duplicate "
                       "check. Returns errors, warnings, the target path and the canonical YAML to write there. "
                       "A missing bibtex is only a warning: the build generates it.",
        "inputSchema": {
            "type": "object", "required": ["entry"],
            "properties": {"entry": {"type": "object", "description": "See schema/paper.schema.json."}},
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
]


class ToolError(Exception):
    """A problem to report to the model, not a protocol failure."""


def call_tool(name: str, args: dict):
    if name == "search_papers":
        return query.search(args.get("query", ""), theme=args.get("theme"), subtheme=args.get("subtheme"),
                            tag=args.get("tag"), paper_type=args.get("type"), year=args.get("year"),
                            limit=int(args.get("limit", 20)))
    if name == "get_paper":
        entry = query.get_paper(str(args.get("id", "")))
        if entry is None:
            raise ToolError(f"no paper with id or former id '{args.get('id')}'")
        return entry
    if name == "list_taxonomy":
        return query.taxonomy()
    if name == "check_duplicate":
        if not any(args.get(k) for k in ("title", "doi", "arxiv_id", "url")):
            raise ToolError("give at least one of title, doi, arxiv_id, url")
        return query.find_duplicates(**{k: str(args.get(k) or "") for k in ("title", "doi", "arxiv_id", "url")})
    if name == "draft_entry":
        from metadata import MetadataError, draft_entry
        from database import load_papers
        try:
            sources: dict = {}
            draft = draft_entry(str(args.get("source", "")), taken={p["id"] for p in load_papers()},
                                sources=sources)
        except MetadataError as exc:
            raise ToolError(str(exc))
        dupes = query.find_duplicates(title=draft["title"], doi=draft.get("doi", ""),
                                      arxiv_id=draft.get("arxiv_id", ""))
        out = {"entry": draft, "already_in_database": dupes, "sources": sources}
        if not draft.get("abstract"):
            out["warning"] = ("No registry holds this paper's abstract. Copy it from the paper itself; "
                              "never write one.")
        return out
    if name == "check_entry":
        entry = args.get("entry")
        if not isinstance(entry, dict):
            raise ToolError("'entry' must be an object")
        return query.check_entry(entry)
    raise ToolError(f"unknown tool '{name}'")


def handle(msg: dict):
    """The response for one request, or None for a notification."""
    method, rid = msg.get("method"), msg.get("id")
    if rid is None:
        return None   # notifications (initialized, cancelled, ...) need no reply

    if method == "initialize":
        asked = (msg.get("params") or {}).get("protocolVersion")
        result = {
            "protocolVersion": asked if asked in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
            "instructions": INSTRUCTIONS,
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        params = msg.get("params") or {}
        try:
            data = call_tool(params.get("name", ""), params.get("arguments") or {})
            text, is_error = json.dumps(data, ensure_ascii=False, indent=1, default=str), False
        except ToolError as exc:
            text, is_error = str(exc), True
        except Exception as exc:  # a bug here must not kill the server
            traceback.print_exc(file=sys.stderr)
            text, is_error = f"internal error: {type(exc).__name__}: {exc}", True
        result = {"content": [{"type": "text", "text": text}], "isError": is_error}
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def main() -> int:
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            reply = handle(msg) if isinstance(msg, dict) else \
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
