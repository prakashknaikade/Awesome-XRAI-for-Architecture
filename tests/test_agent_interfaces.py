"""The CLI (xrai.py) and the MCP server, driven the way an agent drives them."""
import json
import subprocess
import sys

import pytest

from conftest import make_paper
from database import REPO_ROOT
import query


def xrai(*args):
    return subprocess.run([sys.executable, "xrai.py", *args], cwd=REPO_ROOT, capture_output=True, text=True)


# ---- query module --------------------------------------------------------

def test_search_needs_every_word_and_ranks_title_hits_first():
    rows = query.search("floor plan diffusion")
    assert rows and all({"id", "title", "subthemes", "type"} <= set(r) for r in rows)
    assert "diffusion" in rows[0]["title"].lower()


def test_search_filters():
    rows = query.search(subtheme="Quality Control and Validation", paper_type="review", limit=300)
    assert rows and all(r["type"] == "review" and "Quality Control and Validation" in r["subthemes"] for r in rows)


def test_get_paper_by_former_id():
    assert query.get_paper("01d58894")["id"] == "todd2016a"
    assert query.get_paper("no-such-paper") is None


@pytest.mark.parametrize("kwargs", [
    {"arxiv_id": "2308.04079v3"},
    {"url": "https://arxiv.org/pdf/2308.04079.pdf"},
    {"title": "3D Gaussian splatting for real-time radiance field rendering."},
])
def test_find_duplicates(kwargs):
    assert [d["id"] for d in query.find_duplicates(**kwargs)] == ["kerbl20233d"]


def test_check_entry_reports_errors_duplicates_and_returns_yaml():
    ok = query.check_entry(make_paper(id="new2026paper", title="A new paper", arxiv_id="2601.00001",
                                      paper="https://example.org/new", bibtex=""))
    assert ok["valid"], ok["errors"]
    assert ok["path"] == "data/papers/new2026paper.yaml" and ok["yaml"].startswith("id: new2026paper")
    assert any("bibtex" in w for w in ok["warnings"])

    dup = query.check_entry(make_paper(id="kerbl2023again"))
    assert not dup["valid"] and any("already in the database as kerbl20233d" in e for e in dup["errors"])

    # Re-checking an existing entry is not a duplicate of itself.
    assert query.check_entry(query.get_paper("kerbl20233d"))["valid"]


# ---- CLI -----------------------------------------------------------------

def test_cli_search_json():
    out = xrai("search", "gaussian", "splatting", "--json")
    assert out.returncode == 0 and "kerbl20233d" in [r["id"] for r in json.loads(out.stdout)]


def test_cli_check_duplicate_exit_codes():
    assert xrai("check-duplicate", "2308.04079").returncode == 3
    assert xrai("check-duplicate", "10.9999/not-a-real-doi").returncode == 0


def test_cli_check_a_file(tmp_path):
    good = tmp_path / "good.yaml"
    good.write_text(json.dumps(make_paper(id="new2026paper", title="A new paper", arxiv_id="2601.00001",
                                          paper="https://example.org/new", bibtex="")), encoding="utf-8")
    assert xrai("check", str(good)).returncode == 0
    bad = tmp_path / "bad.yaml"
    bad.write_text(json.dumps(make_paper(id="new2026paper", tags=["Not A Tag"])), encoding="utf-8")
    out = xrai("check", str(bad))
    assert out.returncode == 1 and "Not A Tag" in out.stdout


def test_cli_taxonomy_json():
    t = json.loads(xrai("taxonomy", "--json").stdout)
    assert len(t["themes"]) == 6 and len(t["subthemes"]) == 15


# ---- MCP server ----------------------------------------------------------

def mcp(*messages):
    """Send JSON-RPC messages to a fresh server; return its replies by id."""
    proc = subprocess.run([sys.executable, "src/mcp_server.py"], cwd=REPO_ROOT, capture_output=True, text=True,
                          input="\n".join(json.dumps(m) for m in messages) + "\n", timeout=60)
    assert proc.returncode == 0, proc.stderr
    replies = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    return {r["id"]: r for r in replies}


def call(rid, name, arguments):
    return {"jsonrpc": "2.0", "id": rid, "method": "tools/call", "params": {"name": name, "arguments": arguments}}


def tool_json(reply):
    assert reply["result"]["isError"] is False, reply
    return json.loads(reply["result"]["content"][0]["text"])


def test_mcp_handshake_and_tool_list():
    r = mcp({"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "no/such/method"})
    assert r[1]["result"]["protocolVersion"] == "2025-06-18"
    assert r[1]["result"]["capabilities"]["tools"] is not None
    names = {t["name"] for t in r[2]["result"]["tools"]}
    assert names == {"search_papers", "get_paper", "list_taxonomy", "check_duplicate", "draft_entry", "check_entry"}
    assert all(t["annotations"]["readOnlyHint"] for t in r[2]["result"]["tools"])
    assert r[3]["error"]["code"] == -32601
    assert len(r) == 3   # the notification got no reply


def test_mcp_tools():
    r = mcp(call(1, "search_papers", {"query": "gaussian splatting"}),
            call(2, "get_paper", {"id": "01d58894"}),
            call(3, "check_duplicate", {"arxiv_id": "2308.04079"}),
            call(4, "check_entry", {"entry": make_paper(id="kerbl2023again")}),
            call(5, "list_taxonomy", {}),
            call(6, "get_paper", {"id": "nope"}),
            call(7, "check_duplicate", {}))
    assert "kerbl20233d" in [x["id"] for x in tool_json(r[1])]
    assert tool_json(r[2])["id"] == "todd2016a"
    assert tool_json(r[3])[0]["id"] == "kerbl20233d"
    assert tool_json(r[4])["valid"] is False
    assert len(tool_json(r[5])["subthemes"]) == 15
    # Tool-level problems come back as isError results, not protocol errors.
    assert r[6]["result"]["isError"] and "no paper" in r[6]["result"]["content"][0]["text"]
    assert r[7]["result"]["isError"]


def test_mcp_survives_garbage():
    proc = subprocess.run([sys.executable, "src/mcp_server.py"], cwd=REPO_ROOT, capture_output=True, text=True,
                          input='not json\n[1,2]\n{"jsonrpc":"2.0","id":9,"method":"ping"}\n', timeout=30)
    replies = [json.loads(line) for line in proc.stdout.splitlines()]
    assert [r.get("error", {}).get("code") for r in replies[:2]] == [-32700, -32600]
    assert replies[2] == {"jsonrpc": "2.0", "id": 9, "result": {}}
