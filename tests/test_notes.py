import pytest

from sn_docs_mcp.notes import NotesError, search_notes


def test_search_notes_finds_by_title_word(notes_dir):
    hits = search_notes(notes_dir, "reservable")
    assert len(hits) == 1
    h = hits[0]
    assert h.title == "Reservable module basics"
    assert h.path == "wsd/reservable-module.md"
    assert h.public is False
    assert h.sources
    assert h.score == 3


def test_broken_note_skipped(notes_dir):
    assert search_notes(notes_dir, "body") == []


def test_body_score_and_snippet(notes_dir):
    hits = search_notes(notes_dir, "made-up")
    assert hits and "made-up" in hits[0].snippet and hits[0].score == 1


def test_filter_by_product_and_release(notes_dir):
    assert search_notes(notes_dir, "reservable", product="WSD", release="Brazil")
    assert not search_notes(notes_dir, "reservable", product="hs")
    assert not search_notes(notes_dir, "reservable", release="zurich")
    assert search_notes(notes_dir, "reservable", type="concept")
    assert not search_notes(notes_dir, "reservable", type="issue")


def test_public_only_for_boolean_true(notes_dir):
    (notes_dir / "wsd" / "pub.md").write_text(
        '---\ntitle: "Pub reservable"\npublic: "true"\n---\n\nx\n', encoding="utf-8"
    )
    (notes_dir / "wsd" / "pub2.md").write_text(
        '---\ntitle: "Pub2 reservable"\npublic: true\n---\n\nx\n', encoding="utf-8"
    )
    by = {h.path: h for h in search_notes(notes_dir, "reservable")}
    assert by["wsd/pub.md"].public is False
    assert by["wsd/pub2.md"].public is True


def test_index_skipped_and_limit(notes_dir):
    (notes_dir / "INDEX.md").write_text(
        '---\ntitle: "Index reservable"\n---\n', encoding="utf-8"
    )
    assert all(h.path != "INDEX.md" for h in search_notes(notes_dir, "reservable"))
    assert len(search_notes(notes_dir, "reservable", limit=0)) == 0


def test_notes_unset_raises():
    with pytest.raises(NotesError, match="Set SN_NOTES"):
        search_notes(None, "x")


def test_notes_missing_dir_raises(tmp_path):
    with pytest.raises(NotesError):
        search_notes(tmp_path / "nope", "x")
