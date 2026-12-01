"""What changed between two release families, from the docs delta folders."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from sn_docs_mcp.gitdocs import list_dir, read_file, release_families, resolve_ref
from sn_docs_mcp.products import Product, delta_matches
from sn_docs_mcp.topic import parse_topic, strip_html

_PARAS = re.compile(r"\n\s*\n")


class DeltaError(Exception):
    """A plain-sentence error that is safe to show to the model."""


@dataclass(frozen=True)
class DeltaPage:
    title: str
    path: str
    link: str
    text: str


def _unknown(docs: Path, family: str) -> DeltaError:
    known = ", ".join(f.name for f in release_families(docs))
    return DeltaError(f"Unknown release family '{family}'. Known: {known}.")


def _filter(text: str, query: str | None) -> str:
    words = [w.lower() for w in (query or "").split() if w]
    if not words:
        return text
    paras = [p for p in _PARAS.split(text) if p.strip()]
    keep = [
        p for i, p in enumerate(paras)
        if i == 0 or any(w in p.lower() for w in words)
    ]
    return "\n\n".join(keep)


def what_changed(
    docs: Path,
    products: dict[str, Product],
    product: str,
    from_family: str,
    to_family: str,
    query: str | None = None,
    max_chars: int = 8000,
) -> list[DeltaPage]:
    ref = resolve_ref(docs, to_family)
    if ref is None:
        raise _unknown(docs, to_family)
    if from_family not in {f.name for f in release_families(docs)}:
        raise _unknown(docs, from_family)

    folder = f"markdown/delta-{from_family}-{to_family}"
    names = list_dir(docs, ref, folder)
    if not names:
        suffix = f"-{to_family}"
        pairs = sorted(
            n[len("delta-"):-len(suffix)]
            for n in list_dir(docs, ref, "markdown")
            if n.startswith("delta-") and n.endswith(suffix)
        )
        listing = ", ".join(pairs) if pairs else "none"
        raise DeltaError(
            f"No release notes for {from_family} to {to_family}. "
            f"Available pairs into {to_family}: {listing}."
        )

    key = product.lower()
    prod = products.get(key)
    pages: list[DeltaPage] = []
    for name in sorted(names):
        if not name.endswith(".md"):
            continue
        if not delta_matches(prod, key, name):
            continue
        path = f"{folder}/{name}"
        raw = read_file(docs, ref, path)
        if raw is None:
            continue
        topic = parse_topic(path, raw, to_family)
        text = _filter(strip_html(topic.body), query)[:max_chars].strip()
        pages.append(DeltaPage(topic.title, path, topic.link, text))
    return pages
