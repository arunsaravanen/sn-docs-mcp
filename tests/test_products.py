from sn_docs_mcp.products import (
    delta_matches,
    load_products,
    path_globs,
    resolve_product,
)

ESM = "markdown/employee-service-management"


def test_load_products(products_tsv):
    products = load_products(products_tsv)
    assert set(products) == {"wsd", "lsd"}
    assert products["wsd"].delta_glob == "*workplace*"
    assert len(products["wsd"].docs_globs) == 2


def test_load_products_none():
    assert load_products(None) == {}


def test_load_products_skips_comments_and_dash(tmp_path):
    p = tmp_path / "p.tsv"
    p.write_text(
        "key\tdocs_globs\tstore_globs\tdelta_glob\n\n# note\nec\t-\t-\t-\n",
        encoding="utf-8",
    )
    ec = load_products(p)["ec"]
    assert ec.docs_globs == [] and ec.delta_glob is None


def test_path_globs_folder_and_md(products_tsv):
    products = load_products(products_tsv)
    assert f"{ESM}/workplace-reservation-management/*" in path_globs(products["wsd"])
    assert path_globs(products["lsd"]) == [f"{ESM}/legal-*.md"]


def test_path_globs_wildcard_folder():
    from sn_docs_mcp.products import Product

    p = Product("x", ["a/b-*"], None)
    assert path_globs(p) == ["markdown/a/b-*", "markdown/a/b-*/*"]


def test_resolve_known_key(products_tsv):
    products = load_products(products_tsv)
    assert resolve_product("lsd", products) == path_globs(products["lsd"])


def test_resolve_unknown_is_prefix(products_tsv):
    products = load_products(products_tsv)
    assert resolve_product("now-platform", products) == ["markdown/now-platform*"]


def test_delta_matches_product(products_tsv):
    products = load_products(products_tsv)
    assert delta_matches(products["wsd"], "", "brazil-zurich-WorkplaceX.md")
    assert not delta_matches(products["wsd"], "", "brazil-zurich-legal.md")


def test_delta_matches_no_glob():
    from sn_docs_mcp.products import Product

    assert not delta_matches(Product("ec", [], None), "ec", "ec-notes.md")


def test_delta_matches_name_filter():
    assert delta_matches(None, "LEGAL", "x-legalservicedelivery-y.md")
    assert not delta_matches(None, "hr", "x-legal.md")
