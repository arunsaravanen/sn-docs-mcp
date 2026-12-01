"""Product map: product keys to docs folders and delta file globs."""
from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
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


def delta_matches(product: Product | None, name_filter: str, filename: str) -> bool:
    if product is not None:
        if product.delta_glob is None:
            return False
        return fnmatchcase(filename.lower(), product.delta_glob.lower())
    return name_filter.lower() in filename.lower()
