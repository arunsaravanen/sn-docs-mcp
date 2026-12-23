import sqlite3
import threading
import time

import pytest

from conftest import MOBILE, OVERVIEW, RESERVE, ESM, git, topic, write
from sn_docs_mcp import index as index_mod
from sn_docs_mcp.gitdocs import DocsError
from sn_docs_mcp.index import (
    Hit,
    IndexBuilding,
    IndexManager,
    build_index,
    query_terms,
)
from sn_docs_mcp.products import load_products, path_globs

STALE_NOTE = "Results may be one docs fetch behind; the index is rebuilding."


@pytest.fixture
def wsd_globs(products_tsv):
    return path_globs(load_products(products_tsv)["wsd"])


@pytest.fixture
def ready(cfg):
    build_index(cfg, "brazil")
    return IndexManager(cfg)


def test_build_and_search_ranks_title_first(ready, wsd_globs):
    hits, note = ready.search("brazil", "on behalf reservation", globs=wsd_globs)
    assert note == ""
    assert hits
    assert isinstance(hits[0], Hit)
    assert hits[0].title == "Reserve workplace items"
    assert hits[0].path == RESERVE
    assert hits[0].link == "https://example.invalid/docs/reserve-workplace-items.html"
    assert hits[0].topic_type == "task"
    assert "behalf" in hits[0].snippet
    assert MOBILE not in [h.path for h in hits[:1]]


def test_a_word_the_docs_lack_does_not_empty_the_results(ready):
    hits, _ = ready.search("brazil", "reservations zzzunknownword")
    assert hits
    assert {h.path for h in hits} >= {RESERVE, OVERVIEW}


def test_question_words_and_release_names_are_dropped():
    families = frozenset({"brazil", "zurich"})
    assert query_terms("How do I reserve a desk in Brazil?", families) == ["reserve", "desk"]
    assert query_terms("the desk, the Desk", families) == ["desk"]
    assert query_terms("what is this", families) == ["what", "is", "this"]  # nothing else to go on


@pytest.mark.parametrize("name", ["change management", "release management", "now assist", "use case"])
def test_product_words_are_searched(name):
    assert query_terms(name) == name.split()


def test_weak_match_names_the_missing_words(ready):
    _, note = ready.search("brazil", "reservation zzzunknownword")
    assert note.startswith("Weak match: no result has all of your words. Not in any of them: zzzunknownword.")
    _, note = ready.search("brazil", "reservation spaces")
    assert note == ""


def test_long_questions_get_no_weak_match_note(ready):
    _, note = ready.search("brazil", "reservation one2 two2 three2 four2 five2 six2 seven2 eight2")
    assert note == ""


def test_topics_with_all_the_words_rank_first(ready):
    hits, _ = ready.search("brazil", "colleague behalf reserve")
    assert hits[0].path == RESERVE


def test_combined_release_notes_stay_out_of_search(ready):
    hits, _ = ready.search("brazil", "legal delta")
    assert not [h for h in hits if h.path.startswith("markdown/delta-")]
    hits, _ = ready.search("brazil", "legal delta", globs=["markdown/delta-zurich-brazil*"])
    assert hits


def test_topic_type_filter(ready):
    hits, _ = ready.search("brazil", "workplace", topic_type="concept")
    assert hits
    assert all(h.topic_type == "concept" for h in hits)
    assert RESERVE not in [h.path for h in hits]


def test_globs_filter_excludes_other_products(ready, wsd_globs):
    hits, _ = ready.search("brazil", "broken", globs=wsd_globs)
    assert hits == []
    unfiltered, _ = ready.search("brazil", "broken")
    assert unfiltered
    hits, _ = ready.search("brazil", "workplace", globs=wsd_globs)
    assert hits
    assert all(h.path.startswith(f"{ESM}/workplace-") for h in hits)


def test_special_characters_query_does_not_raise(ready):
    hits, note = ready.search("brazil", '"reserve" AND (desk) -on: *')
    assert hits
    assert note == ""


def test_empty_query_raises_value_error(ready):
    with pytest.raises(ValueError, match="Give a few words to search for."):
        ready.search("brazil", " -:* ")


def test_limit(ready):
    hits, _ = ready.search("brazil", "workplace", limit=1)
    assert len(hits) == 1


def test_unknown_family_raises(cfg):
    mgr = IndexManager(cfg)
    with pytest.raises(DocsError, match="Unknown release family 'tokyo'. Known: brazil, zurich."):
        mgr.status("tokyo")
    with pytest.raises(DocsError):
        build_index(cfg, "tokyo")


def test_missing_index_raises_building_and_starts_thread(cfg):
    mgr = IndexManager(cfg)
    assert mgr.status("brazil") == "missing"
    start = time.monotonic()
    with pytest.raises(IndexBuilding) as exc:
        mgr.search("brazil", "reserve")
    assert time.monotonic() - start < 1
    assert str(exc.value) == (
        "Building the brazil index for the first time, ask again in about 2 minutes."
    )
    mgr.wait("brazil", timeout=30)
    assert mgr.status("brazil") == "ready"
    hits, note = mgr.search("brazil", "reserve")
    assert hits and note == ""


def test_stale_after_new_commit(cfg, docs_upstream, docs_repo):
    build_index(cfg, "brazil")
    mgr = IndexManager(cfg)
    assert mgr.status("brazil") == "ready"
    new = f"{ESM}/workplace-reservation-management/cancel-reservation.md"
    write(
        docs_upstream,
        new,
        topic("Cancel a reservation", "Cancel.", "brazil", "task", "Cancel a booking."),
    )
    git(docs_upstream, "add", "-A")
    git(docs_upstream, "commit", "-q", "-m", "new topic")
    git(docs_repo, "fetch", "-q", "origin")
    assert mgr.status("brazil") == "stale"
    hits, note = mgr.search("brazil", "reserve")
    assert hits
    assert note == STALE_NOTE
    mgr.wait("brazil", timeout=30)
    assert mgr.status("brazil") == "ready"
    hits, note = mgr.search("brazil", "cancel")
    assert note == ""
    assert new in [h.path for h in hits]


def test_atomic_replace_no_tmp_left(cfg):
    path = build_index(cfg, "brazil")
    assert path == cfg.cache_dir / "brazil.db"
    assert path.exists()
    assert not (cfg.cache_dir / "brazil.db.tmp").exists()
    assert sorted(p.name for p in cfg.cache_dir.iterdir()) == ["brazil.db", "brazil.db.lock"]
    build_index(cfg, "brazil")
    assert sorted(p.name for p in cfg.cache_dir.iterdir()) == ["brazil.db", "brazil.db.lock"]


def test_overlapping_builds_are_serialized(cfg, monkeypatch):
    real_iter = index_mod.iter_markdown
    lock = threading.Lock()
    active = [0]
    peak = [0]

    def slow_iter(docs, ref):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        try:
            for item in real_iter(docs, ref):
                time.sleep(0.05)
                yield item
        finally:
            with lock:
                active[0] -= 1

    monkeypatch.setattr(index_mod, "iter_markdown", slow_iter)
    errors = []

    def run():
        try:
            build_index(cfg, "brazil")
        except Exception as e:  # pragma: no cover - reported below
            errors.append(e)

    workers = [threading.Thread(target=run) for _ in range(2)]
    for w in workers:
        w.start()
    for w in workers:
        w.join(30)
    assert errors == []
    assert peak[0] == 1
    assert not (cfg.cache_dir / "brazil.db.tmp").exists()
    con = sqlite3.connect(cfg.cache_dir / "brazil.db")
    try:
        stored = con.execute("SELECT value FROM meta WHERE key = 'commit'").fetchone()[0]
        count = con.execute("SELECT count(*) FROM docs").fetchone()[0]
    finally:
        con.close()
    assert stored == git(cfg.docs_dir, "rev-parse", "origin/brazil").strip()
    assert count == 6
    assert IndexManager(cfg).status("brazil") == "ready"


def test_failed_first_build_is_reported_as_one_sentence(cfg, monkeypatch):
    def broken(c, family):
        raise RuntimeError("disk full.\nmore detail")

    monkeypatch.setattr(index_mod, "build_index", broken)
    mgr = IndexManager(cfg)
    with pytest.raises(IndexBuilding):
        mgr.search("brazil", "reserve")
    mgr.wait("brazil", timeout=30)
    with pytest.raises(DocsError) as exc:
        mgr.search("brazil", "reserve")
    assert str(exc.value) == "Building the brazil index failed: disk full."
    mgr.wait("brazil", timeout=30)


def test_ensure_starts_one_thread_per_family(cfg, monkeypatch):
    release = threading.Event()
    calls = []
    real = index_mod.build_index

    def slow(c, family):
        calls.append(family)
        release.wait(10)
        return real(c, family)

    monkeypatch.setattr(index_mod, "build_index", slow)
    mgr = IndexManager(cfg)
    results = []
    workers = [
        threading.Thread(target=lambda: results.append(mgr.ensure("brazil")))
        for _ in range(8)
    ]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    assert results == ["building"] * 8
    assert mgr.status("brazil") == "building"
    release.set()
    mgr.wait("brazil", timeout=30)
    assert calls == ["brazil"]
    assert mgr.status("brazil") == "ready"
    assert mgr.ensure("brazil") == "ready"


def test_build_skips_when_index_is_current(cfg, monkeypatch):
    build_index(cfg, "brazil")
    calls = []
    real_iter = index_mod.iter_markdown
    monkeypatch.setattr(
        index_mod, "iter_markdown", lambda *a: calls.append(1) or real_iter(*a)
    )
    build_index(cfg, "brazil")
    assert calls == []


def test_old_schema_index_is_rebuilt(cfg):
    path = build_index(cfg, "brazil")
    con = sqlite3.connect(path)
    con.execute("DELETE FROM meta WHERE key = 'schema'")
    con.commit()
    con.close()
    assert IndexManager(cfg).status("brazil") == "stale"
    build_index(cfg, "brazil")
    assert IndexManager(cfg).status("brazil") == "ready"
