import pytest

from conftest import DELTA_LSD, DELTA_WSD, git, topic, write
from sn_docs_mcp.delta import DeltaError, DeltaPage, what_changed
from sn_docs_mcp.products import load_products

DELTA_REC = (
    "markdown/delta-zurich-brazil/brazil-zurich-recurringreservations-release-notes.md"
)
REC_BODY = """## Reservation changes

<table><tr><th>Area</th><th>Change</th></tr><tr><td>

[WSD Recurring Reservation API](https://example.com/rec)

</td><td>

Recurring reservations now honor DST.

</td></tr><tr><td>

Mobile badge

</td><td>

Badge colors updated.

</td></tr></table>

## Other

Unrelated paragraph.
"""


@pytest.fixture
def rec_repo(docs_upstream, docs_repo):
    write(
        docs_upstream, DELTA_REC,
        topic("Recurring delta", "Changes.", "brazil", "reference", REC_BODY),
    )
    git(docs_upstream, "add", "-A")
    git(docs_upstream, "commit", "-q", "-m", "recurring delta")
    git(docs_repo, "fetch", "-q", "origin")
    return docs_repo


def test_wsd_zurich_to_brazil(docs_repo, products_tsv):
    products = load_products(products_tsv)
    pages = what_changed(docs_repo, products, "wsd", "zurich", "brazil")
    assert len(pages) == 1
    page = pages[0]
    assert isinstance(page, DeltaPage)
    assert page.path == DELTA_WSD
    assert page.title == "Workplace delta"
    assert page.link == (
        f"https://github.com/ServiceNow/ServiceNowDocs/blob/brazil/{DELTA_WSD}"
    )
    assert "Reservation changes" in page.text
    assert "<" not in page.text


def test_query_filters_lines(docs_repo, products_tsv):
    products = load_products(products_tsv)
    pages = what_changed(
        docs_repo, products, "wsd", "zurich", "brazil", query="reservation"
    )
    assert len(pages) == 1
    assert "Reservation changes" in pages[0].text
    with pytest.raises(DeltaError, match="No delta entries matched the query"):
        what_changed(docs_repo, products, "wsd", "zurich", "brazil", query="zzzz")


def test_query_returns_matching_table_row(rec_repo):
    pages = what_changed(rec_repo, {}, "recurring", "zurich", "brazil", query="reservation")
    assert len(pages) == 1
    text = pages[0].text
    lines = text.split("\n")
    assert "## Reservation changes" in lines
    assert "Area | Change" in lines
    assert any(
        "WSD Recurring Reservation API" in ln and "honor DST" in ln and " | " in ln
        for ln in lines
    )
    assert "Mobile badge" not in text
    assert "Unrelated" not in text


def test_query_is_tokenized_like_search(rec_repo):
    pages = what_changed(
        rec_repo, {}, "recurring", "zurich", "brazil", query='"mobile," badge'
    )
    assert "Mobile badge | Badge colors updated." in pages[0].text
    assert "honor DST" not in pages[0].text


def test_no_query_keeps_rows_on_one_line(rec_repo):
    pages = what_changed(rec_repo, {}, "recurring", "zurich", "brazil")
    assert "Mobile badge | Badge colors updated." in pages[0].text
    assert "Unrelated paragraph." in pages[0].text


def test_max_chars_trims(docs_repo, products_tsv):
    products = load_products(products_tsv)
    pages = what_changed(docs_repo, products, "wsd", "zurich", "brazil", max_chars=10)
    assert len(pages[0].text) <= 10


def test_missing_pair_lists_available(docs_repo, products_tsv):
    products = load_products(products_tsv)
    with pytest.raises(DeltaError) as exc:
        what_changed(docs_repo, products, "wsd", "yokohama", "brazil")
    assert "zurich" in str(exc.value)


def test_missing_pair_none_available(docs_repo, products_tsv):
    products = load_products(products_tsv)
    with pytest.raises(DeltaError) as exc:
        what_changed(docs_repo, products, "wsd", "brazil", "zurich")
    assert "none" in str(exc.value)


def test_unknown_family(docs_repo, products_tsv):
    products = load_products(products_tsv)
    with pytest.raises(DeltaError, match="Unknown release family 'nope'"):
        what_changed(docs_repo, products, "wsd", "zurich", "nope")
    with pytest.raises(DeltaError, match="Unknown release family 'nope'. Known: "):
        what_changed(docs_repo, products, "wsd", "nope", "brazil")


def test_name_filter_without_products(docs_repo):
    pages = what_changed(docs_repo, {}, "legal", "zurich", "brazil")
    assert [p.path for p in pages] == [DELTA_LSD]


def test_no_matching_page_returns_empty(docs_repo):
    assert what_changed(docs_repo, {}, "nomatch", "zurich", "brazil") == []
