import pytest

from conftest import DELTA_LSD, DELTA_WSD
from sn_docs_mcp.delta import DeltaError, DeltaPage, what_changed
from sn_docs_mcp.products import load_products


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


def test_query_filters_paragraphs(docs_repo, products_tsv):
    products = load_products(products_tsv)
    pages = what_changed(
        docs_repo, products, "wsd", "zurich", "brazil", query="reservation"
    )
    assert len(pages) == 1
    assert "Reservation changes" in pages[0].text
    none = what_changed(docs_repo, products, "wsd", "zurich", "brazil", query="zzzz")
    assert none[0].text.strip()  # first paragraph is always kept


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
