import asyncio
import subprocess
from pathlib import Path

import pytest

from sn_docs_mcp import server as srv
from sn_docs_mcp.index import build_index
from sn_docs_mcp.server import build_server, main

ROOT = Path(__file__).resolve().parent.parent


def call(server, name, **args) -> str:
    res = asyncio.run(server.call_tool(name, args))
    if hasattr(res, "content"):
        content = res.content
    elif isinstance(res, tuple):
        content = res[0]
    else:
        content = res
    return "".join(c.text for c in content if hasattr(c, "text"))


@pytest.fixture
def server(cfg):
    build_index(cfg, "brazil")
    build_index(cfg, "zurich")
    return build_server(cfg)


def test_tools_and_instructions(server):
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {
        "list_families", "search_docs", "get_topic",
        "what_changed", "search_notes", "list_products",
    }
    assert server.instructions.startswith("Answer ServiceNow product questions")
    assert "'Not in the docs'" in server.instructions


def test_list_families_excludes_noise(server, cfg):
    out = call(server, "list_families")
    assert "brazil" in out and "zurich" in out
    names = [l.split()[0] for l in out.splitlines()[1:]]
    assert names == ["brazil", "zurich"]
    assert "(2 families)" in out


def test_search_docs_text(server):
    out = call(server, "search_docs", query="reserve on behalf")
    assert out.startswith('search_docs  family=brazil  product=-  query=reserve on behalf  (')
    assert "1. Reserve workplace items  [task]" in out
    assert "https://example.invalid/docs/reserve-workplace-items.html" in out


def test_search_docs_product_filter(server):
    out = call(server, "search_docs", query="agent", product="WSD")
    assert "product=WSD" in out
    assert "Use the workplace agent on mobile" in out


def test_search_docs_unknown_family(server):
    out = call(server, "search_docs", query="reserve", family="nope")
    assert out == "Unknown release family 'nope'. Known: brazil, zurich."
    assert "Traceback" not in out


def test_search_docs_empty_query(server):
    assert "Give a few words" in call(server, "search_docs", query="  ")


def test_search_docs_empty_query_starts_no_build(cfg):
    s = build_server(cfg)  # no index built yet
    assert "Give a few words" in call(s, "search_docs", query="  ")
    assert not (cfg.cache_dir / "brazil.db").exists()
    assert not (cfg.cache_dir / "brazil.db.lock").exists()


def test_search_docs_header_does_not_double_quotes(server):
    out = call(server, "search_docs", query='"reserve"')
    assert out.splitlines()[0].count('"') == 2


def test_get_topic_ok(server):
    out = call(server, "get_topic", path="markdown/employee-service-management/workplace-reservation-management/reserve-workplace-items.md")
    assert out.startswith("# Reserve workplace items\nlink: https://example.invalid")
    assert "On behalf of" in out and "[cut at" not in out


def test_get_topic_title_once(server, cfg, docs_upstream):
    from conftest import git, topic, write
    path = "markdown/employee-service-management/h1-topic.md"
    write(docs_upstream, path, topic("H1 topic", "d", "brazil", "concept", "# H1 topic\n\nBody text."))
    git(docs_upstream, "add", "-A")
    git(docs_upstream, "commit", "-q", "-m", "h1")
    git(cfg.docs_dir, "fetch", "-q", "origin")
    out = call(server, "get_topic", path=path)
    assert out.count("H1 topic") == 1
    assert "Body text." in out


def test_get_topic_cut(server):
    out = call(server, "get_topic", path="markdown/employee-service-management/workplace-reservation-management/reserve-workplace-items.md", max_chars=50)
    assert out.endswith("[cut at 50 characters; ask with a query or a larger max_chars for more]")


def test_get_topic_bad_path(server):
    for p in ("../etc/passwd", "markdown/x.txt", "notes/x.md"):
        out = call(server, "get_topic", path=p)
        assert "markdown/" in out and "Traceback" not in out


def test_get_topic_missing_on_family(server):
    out = call(server, "get_topic", path="markdown/employee-service-management/workplace-agent-for-mobile/use-workplace-agent-mobile.md", family="zurich")
    assert "No topic at" in out and "zurich" in out


def test_what_changed_text(server):
    out = call(server, "what_changed", product="WSD", from_family="zurich", to_family="brazil")
    assert out.startswith("what_changed  product=wsd  zurich to brazil  (1 pages)")
    assert "## Workplace delta" in out and "link: " in out


def test_what_changed_unknown_family(server):
    out = call(server, "what_changed", product="wsd", from_family="zurich", to_family="nope")
    assert out == "Unknown release family 'nope'. Known: brazil, zurich."
    out = call(server, "what_changed", product="wsd", from_family="store", to_family="brazil")
    assert out == "Unknown release family 'store'. Known: brazil, zurich."


def test_what_changed_query_no_match(server):
    out = call(server, "what_changed", product="wsd", from_family="zurich", to_family="brazil", query="zzzz")
    assert out == "No delta entries matched the query for wsd from zurich to brazil."


def test_what_changed_compares_pages_when_release_notes_are_silent(server):
    out = call(
        server, "what_changed", product="Workplace Reservation Management",
        from_family="zurich", to_family="brazil", query="reserve colleague",
    )
    assert "(0 pages)" in out.splitlines()[0]
    assert "# Docs pages compared, zurich against brazil (not release notes)" in out
    assert "brazil only: Reserve items for a colleague using On behalf of in the form." in out


def test_what_changed_needs_two_families(server):
    out = call(server, "what_changed", product="wsd", from_family="brazil", to_family="brazil")
    assert out == "Give two different release families to compare."


def test_what_changed_says_when_no_page_matches(server):
    out = call(server, "what_changed", product="WSD", from_family="zurich", to_family="brazil", query="updated")
    assert "Workplace delta" in out and "No compared page matches the query." in out


def test_what_changed_total_is_capped(server, monkeypatch):
    from sn_docs_mcp.delta import DeltaPage
    pages = [DeltaPage(f"P{i}", f"p{i}", f"l{i}", "x" * 7000) for i in range(10)]
    monkeypatch.setattr(srv, "delta_what_changed", lambda *a, **k: pages)
    out = call(server, "what_changed", product="wsd", from_family="zurich", to_family="brazil")
    assert len(out) <= srv.MAX_TOTAL_CHARS + 200
    assert out.endswith("more pages; narrow the product or add a query]")
    assert "(10 pages)" in out.splitlines()[0]


def test_what_changed_empty(server):
    out = call(server, "what_changed", product="zzz", from_family="zurich", to_family="brazil")
    assert out == 'No zurich to brazil release notes match product "zzz".'


def test_search_notes_label_free_text(server):
    out = call(server, "search_notes", query="reservable")
    assert out.startswith('search_notes  query=reservable  (1 notes)')
    assert "1. Reservable module basics  [concept, wsd, brazil, public: no]" in out
    assert "path: wsd/reservable-module.md" in out
    assert "sources:" in out and "https://example.invalid/docs/reservable-module.html" in out


def test_search_notes_none_and_error(server, cfg):
    assert call(server, "search_notes", query="qqqq") == "No notes match: qqqq"
    import dataclasses
    s2 = build_server(dataclasses.replace(cfg, notes_dir=None))
    assert call(s2, "search_notes", query="x") == "Set SN_NOTES to your notes folder to search notes."


def test_list_products(server, cfg):
    out = call(server, "list_products")
    assert out.splitlines()[0].startswith("wsd: employee-service-management/workplace-reservation-management ")


def test_list_products_without_file(cfg):
    import dataclasses
    s = build_server(dataclasses.replace(cfg, products_path=None))
    assert call(s, "list_products").startswith("No product map loaded. Set SN_PRODUCTS")


def test_unexpected_error_is_plain(cfg, monkeypatch):
    s = build_server(cfg)
    def boom(*a, **k):
        raise KeyError("x")
    monkeypatch.setattr(srv, "release_families", boom)
    assert call(s, "list_families") == "Something went wrong: KeyError. Check the server log."


def test_cli_index(cfg, monkeypatch, capsys):
    monkeypatch.setenv("SN_DOCS", str(cfg.docs_dir))
    monkeypatch.setenv("SN_DOCS_CACHE", str(cfg.cache_dir))
    assert main(["index", "brazil"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("brazil: 6 topics, commit ")


def test_cli_index_failure_has_reason(cfg, monkeypatch, capsys):
    monkeypatch.setenv("SN_DOCS", str(cfg.docs_dir))
    monkeypatch.setenv("SN_DOCS_CACHE", str(cfg.cache_dir))

    def broken(c, family):
        raise OSError("No space left on device")

    monkeypatch.setattr(srv, "build_index", broken)
    assert main(["index", "brazil"]) == 1
    assert capsys.readouterr().err.strip() == (
        "Could not build the brazil index: No space left on device."
    )


def test_cli_index_usage(capsys):
    assert main(["index"]) == 2
    assert "usage" in capsys.readouterr().out.lower()


def test_cli_index_unknown_family(cfg, monkeypatch, capsys):
    monkeypatch.setenv("SN_DOCS", str(cfg.docs_dir))
    monkeypatch.setenv("SN_DOCS_CACHE", str(cfg.cache_dir))
    assert main(["index", "nope"]) == 1
    assert "Unknown release family" in capsys.readouterr().err


def test_no_em_dash_in_repo():
    bad = []
    files = [p for p in (ROOT / "src").rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    files += [p for p in (ROOT / "tests").rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    files += [p for p in (ROOT / "bench").rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    files += [ROOT / n for n in ("README.md", "BUILD.md", "pyproject.toml") if (ROOT / n).exists()]
    for p in files:
        try:
            if chr(0x2014) in p.read_text(encoding="utf-8"):
                bad.append(str(p))
        except UnicodeDecodeError:
            pass
    assert bad == []


def test_search_notes_caps_sources(server, cfg):
    many = "".join(f"  - https://example.invalid/docs/s{i}.html\n" for i in range(7))
    (cfg.notes_dir / "wsd" / "many-sources.md").write_text(
        "---\ntitle: \"Many sources note\"\nproduct: wsd\ntype: concept\nrelease: brazil\n"
        "public: false\nsources:\n" + many + "updated: 2026-12-01\n---\n\nZebracorn text.\n"
    )
    out = call(server, "search_notes", query="zebracorn")
    assert "https://example.invalid/docs/s2.html" in out
    assert "https://example.invalid/docs/s3.html" not in out
    assert "(4 more sources in the note)" in out
