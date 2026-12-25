"""What changed between two release families, from the docs delta folders."""
from __future__ import annotations

import re
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from sn_docs_mcp.gitdocs import list_dir, read_file, release_families, resolve_ref
from sn_docs_mcp.index import query_terms
from sn_docs_mcp.products import Product, closest_names, match_names
from sn_docs_mcp.topic import has_term, parse_topic, strip_html

_ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.I | re.S)
_CELL = re.compile(r"<t([dh])\b[^>]*>(.*?)</t[dh]>", re.I | re.S)
_TABLE_OPEN = re.compile(r"<table\b[^>]*>", re.I)
_BULLET = re.compile(r"^-[ \t]+", re.M)
HEADER, ROW, TABLE = "\x01H", "\x01R", "\x01T"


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


def _row_line(match: re.Match) -> str:
    """One line per table row; a cell that lists several notes gives one line per note."""
    header = False
    raw = []
    for kind, inner in _CELL.findall(match.group(1)):
        header = header or kind.lower() == "h"
        raw.append(strip_html(inner))
    if not any(raw):
        return "\n"
    if header:
        return f"\n{HEADER}{' | '.join(' '.join(c.split()) for c in raw)}\n"
    lead = [" ".join(c.split()) for c in raw[:-1]]
    notes = [" ".join(n.split()) for n in _BULLET.split(raw[-1])]
    notes = [n for n in notes if n] or [""]
    return "\n" + "".join(f"{ROW}{' | '.join([*lead, n])}\n" for n in notes)


def _lines(body: str) -> list[str]:
    """Body as lines: each table row is one line, marked with a prefix."""
    body = _TABLE_OPEN.sub(f"\n{TABLE}\n", body)
    body = _ROW.sub(_row_line, body)
    return [ln for ln in strip_html(body).split("\n") if ln.strip()]


def _filter(body: str, terms: list[str], max_chars: int) -> str:
    """The body, or the entries that have the terms: the fuller matches when all would not fit."""
    lines = _lines(body)
    text = _pick(lines, terms, 1)
    for need in range(2, len(terms) + 1):
        if len(text) <= max_chars:
            break
        text = _pick(lines, terms, need) or text
    return text[:max_chars].strip()


def _pick(lines: list[str], terms: list[str], need: int) -> str:
    out: list[str] = []
    heading = header = shown_heading = shown_header = ""
    for ln in lines:
        if ln.startswith(TABLE):
            header = shown_header = ""
            continue
        if ln.startswith(HEADER):
            header = ln[len(HEADER):]
            continue
        is_row = ln.startswith(ROW)
        text = ln[len(ROW):] if is_row else ln
        if not is_row and ln.startswith("#"):
            heading = text
            continue
        if terms and sum(has_term(text.lower(), t) for t in terms) < need:
            continue
        if heading and heading != shown_heading:
            out.append(heading)
            shown_heading = heading
        if is_row and header and header != shown_header:
            out.append(header)
            shown_header = header
        out.append(text)
    return "\n".join(out)


def _delta_names(prod: Product | None, key: str, names: list[str], prefix: str) -> list[str]:
    if prod is not None:
        glob = (prod.delta_glob or "").lower()
        return [n for n in names if fnmatchcase(n.lower(), glob)]
    slugs = {n.lower().removeprefix(prefix).removesuffix(".md").removesuffix("-release-notes"): n for n in names}
    found = match_names(key, list(slugs))
    if not found and (near := closest_names(key, list(slugs))):
        raise DeltaError(
            f'No release note page is named "{key}". Closest names: {", ".join(near)}.'
        )
    return [slugs[s] for s in found]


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
    terms = query_terms(query) if query and query.strip() else []
    candidates = 0
    pages: list[DeltaPage] = []
    markdown = sorted(n for n in names if n.endswith(".md"))
    for name in _delta_names(prod, key, markdown, f"{to_family}-{from_family}-"):
        path = f"{folder}/{name}"
        raw = read_file(docs, ref, path)
        if raw is None:
            continue
        candidates += 1
        topic = parse_topic(path, raw, to_family)
        text = _filter(topic.body, terms, max_chars)
        if terms and not text:
            continue
        pages.append(DeltaPage(topic.title, path, topic.link, text))
    if terms and candidates and not pages:
        raise DeltaError(
            f"No delta entries matched the query for {product} from {from_family} to {to_family}."
        )
    return pages
