from conftest import ESM, OVERVIEW, RESERVE, git, topic, write
from sn_docs_mcp.pagediff import compare_pages
from sn_docs_mcp.products import load_products

NAME = "Workplace Reservation Management"


def test_shows_the_lines_that_differ_with_both_links(docs_repo):
    c = compare_pages(docs_repo, {}, NAME, "zurich", "brazil", "reserve colleague")
    assert c.folders == ["employee-service-management/workplace-reservation-management"]
    assert (c.changed, c.added, c.removed) == (1, 1, 0)
    page = c.pages[0]
    assert (page.title, page.status) == ("Reserve workplace items", "changed")
    assert page.was == ["Select an item and choose Reserve to book it."]
    assert page.now == ["Reserve items for a colleague using On behalf of in the form."]
    assert page.old_link.endswith(f"/zurich/{RESERVE}")
    assert page.new_link == "https://example.invalid/docs/reserve-workplace-items.html"


def test_folder_path_and_product_key_work_too(docs_repo, products_tsv):
    by_folder = compare_pages(docs_repo, {}, f"{ESM}/workplace-reservation-management", "zurich", "brazil")
    assert (by_folder.changed, by_folder.added) == (1, 1)
    assert by_folder.pages == []  # counts only without a query
    by_key = compare_pages(docs_repo, load_products(products_tsv), "wsd", "zurich", "brazil", "agent")
    assert by_key.pages[0].status == "added"


def test_no_folder_or_no_match(docs_repo):
    assert compare_pages(docs_repo, {}, "Nothing Like It", "zurich", "brazil", "x") is None
    assert compare_pages(docs_repo, {}, NAME, "zurich", "brazil", "zzzz").pages == []


def test_a_renamed_page_is_compared_by_title(docs_upstream, docs_repo):
    git(docs_upstream, "mv", RESERVE, RESERVE.replace(".md", "-new.md"))
    git(docs_upstream, "commit", "-q", "-m", "rename")
    git(docs_repo, "fetch", "-q", "origin")
    c = compare_pages(docs_repo, {}, NAME, "zurich", "brazil", "reserve")
    assert (c.changed, c.added, c.removed) == (1, 1, 0)
    assert c.pages[0].status == "changed"


def test_markup_and_step_numbers_are_not_changes(docs_upstream, docs_repo):
    for branch, body in (("zurich", "1. Select **Save**.\n\n[Old](a.md)"), ("brazil", "2. Select Save.\n\n[New](b.md)")):
        git(docs_upstream, "checkout", "-q", branch)
        write(docs_upstream, OVERVIEW, topic("Overview", "x", branch, "concept", body))
        git(docs_upstream, "add", "-A")
        git(docs_upstream, "commit", "-q", "-m", "same text")
    git(docs_repo, "fetch", "-q", "origin")
    c = compare_pages(docs_repo, {}, NAME, "zurich", "brazil", "select save overview")
    assert "Overview" not in [p.title for p in c.pages]


def test_small_but_real_edits_are_changes(docs_upstream, docs_repo):
    for branch, value in (("zurich", "Wait -5 (1.5 max) for a/write"), ("brazil", "Wait 5 (15 max) for b/write")):
        git(docs_upstream, "checkout", "-q", branch)
        write(docs_upstream, OVERVIEW, topic("Overview", "x", branch, "concept", value))
        git(docs_upstream, "add", "-A")
        git(docs_upstream, "commit", "-q", "-m", "edit")
    git(docs_repo, "fetch", "-q", "origin")
    page = compare_pages(docs_repo, {}, NAME, "zurich", "brazil", "wait max").pages[0]
    assert (page.was, page.now) == (["Wait -5 (1.5 max) for a/write"], ["Wait 5 (15 max) for b/write"])
