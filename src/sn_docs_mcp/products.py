"""Product map: product keys to docs folders and delta file globs."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Product:
    key: str
    docs_globs: list[str]
    delta_glob: str | None


def _cols(value: str) -> list[str]:
    value = value.strip()
    return [] if value in ("", "-") else value.split()


def load_products(path: Path | None) -> dict[str, Product]:
    if path is None:
        return {}
    products: dict[str, Product] = {}
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    for n, line in enumerate(lines):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cells = line.split("\t")
        if n == 0 and cells[0].strip() == "key":
            continue
        key = cells[0].strip()
        if not key:
            continue
        docs = _cols(cells[1]) if len(cells) > 1 else []
        delta = cells[3].strip() if len(cells) > 3 else "-"
        products[key] = Product(key, docs, None if delta in ("", "-") else delta)
    return products


def path_globs(product: Product) -> list[str]:
    out: list[str] = []
    for g in product.docs_globs:
        if g.endswith(".md"):
            out.append(f"markdown/{g}")
        elif "*" in g:
            out += [f"markdown/{g}", f"markdown/{g}/*"]
        else:
            out.append(f"markdown/{g}/*")
    return out


def resolve_product(name: str, products: dict[str, Product]) -> list[str]:
    if name in products:
        return path_globs(products[name])
    return [f"markdown/{name}*"]


_PAREN = re.compile(r"\([^)]*\)")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
SHORT = 4  # letters; shorter names turn up inside unrelated words
_OLD_AI, _NEW_AI = "nowassist", "servicenowotto"  # renamed between Zurich and Brazil


def slug(name: str) -> str:
    """How the docs spell a product in a file name: letters and digits only."""
    last = name.lower().rstrip("/").rsplit("/", 1)[-1]
    return _NON_ALNUM.sub("", _PAREN.sub("", last).replace("&", "and"))


def _words(name: str) -> list[str]:
    last = name.lower().rstrip("/").rsplit("/", 1)[-1]
    return [w for w in _NON_ALNUM.split(_PAREN.sub("", last)) if w not in ("", "and", "for", "in", "the")]


def match_names(name: str, slugs: list[str]) -> list[str]:
    """The slugs a product name means: exact spelling, then part of a name, then all its words."""
    want = slug(name)
    if not want:
        return []
    wanted = {want, want.replace(_OLD_AI, _NEW_AI), want.replace(_NEW_AI, _OLD_AI)}
    words = _words(name)
    if len(want) <= SHORT:  # "AI" is not in "retail"
        return [s for s in slugs if s == want] or [
            s for s in slugs if s.startswith(want) or s.endswith(want)
        ]
    for test in (
        lambda s: s in wanted,
        lambda s: any(w in s for w in wanted),
        lambda s: all(w in s for w in words),
    ):
        found = [s for s in slugs if test(s)]
        if found:
            return found
    return []


_GENERIC = frozenset({"management", "service", "services", "core", "operations", "application", "servicenow"})


def closest_names(name: str, slugs: list[str], limit: int = 5) -> list[str]:
    """Slugs that share the words that set this product apart, for a helpful error."""
    words = [w for w in _words(name) if w not in _GENERIC and len(w) > 2]
    score = {s: sum(len(w) for w in words if w in s) for s in slugs}
    return sorted((s for s in slugs if score[s]), key=lambda s: (-score[s], len(s)))[:limit]
