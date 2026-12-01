"""Environment-driven configuration."""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    docs_dir: Path
    cache_dir: Path
    products_path: Path | None
    notes_dir: Path | None


def _path(value: str) -> Path:
    return Path(value).expanduser()


def load_config(env: Mapping[str, str] | None = None) -> Config:
    if env is None:
        env = os.environ
    return Config(
        docs_dir=_path(env.get("SN_DOCS") or "~/Projects/ServiceNowDocs"),
        cache_dir=_path(env.get("SN_DOCS_CACHE") or "~/.cache/sn-docs-mcp"),
        products_path=_path(env["SN_PRODUCTS"]) if env.get("SN_PRODUCTS") else None,
        notes_dir=_path(env["SN_NOTES"]) if env.get("SN_NOTES") else None,
    )
