from pathlib import Path

from sn_docs_mcp.config import Config, load_config


def test_defaults():
    cfg = load_config({})
    assert isinstance(cfg, Config)
    assert cfg.docs_dir == Path.home() / "Projects/ServiceNowDocs"
    assert cfg.cache_dir == Path.home() / ".cache/sn-docs-mcp"
    assert cfg.products_path is None
    assert cfg.notes_dir is None


def test_env_overrides():
    cfg = load_config(
        {
            "SN_DOCS": "~/d",
            "SN_DOCS_CACHE": "~/c",
            "SN_PRODUCTS": "~/p.tsv",
            "SN_NOTES": "~/n",
        }
    )
    home = Path.home()
    assert cfg.docs_dir == home / "d"
    assert cfg.cache_dir == home / "c"
    assert cfg.products_path == home / "p.tsv"
    assert cfg.notes_dir == home / "n"
