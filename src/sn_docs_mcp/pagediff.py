"""What changed between two releases, from the docs pages themselves.

Release notes leave things out. This compares a product's pages in the two releases and reports
the lines that differ. It shows what the docs changed, which is not always a product change.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from sn_docs_mcp.gitdocs import list_blobs, read_blobs, resolve_ref
from sn_docs_mcp.index import query_terms
from sn_docs_mcp.products import Product, match_names, path_globs, slug
from sn_docs_mcp.topic import Topic, parse_topic, strip_html

_STEP = re.compile(r"^\d+\.\s+")
_NAV = re.compile(r"\[[^\]]*\]\([^)]*\)")  # a line that is only a link to a related page

MAX_FOLDERS = 3
MAX_FILES = 1500  # changed files read for one question
MAX_PAGE_CHARS = 2500


@dataclass(frozen=True)
class PageChange:
    title: str
    status: str  # "changed", "added" or "removed"
    old_link: str
    new_link: str
    was: list[str]
    now: list[str]


@dataclass(frozen=True)
class Comparison:
    folders: list[str]
    changed: int
    added: int
    removed: int
    pages: list[PageChange]  # best matches for the query, empty without one


def find_folders(paths: set[str], products: dict[str, Product], name: str) -> list[str]:
    """Globs for the docs folders a product name, key or folder path means."""
    key = name.lower().strip().strip("/").removeprefix("markdown/")
    if key in products:
        return path_globs(products[key])
    folders = {p.rsplit("/", 1)[0] for p in paths} - {"markdown"}
    folders = {f for f in folders if not f.startswith("markdown/delta-")}
    if f"markdown/{key}" in folders:
        return [f"markdown/{key}/*"]
    by_slug: dict[str, list[str]] = {}
    for f in sorted(folders):
        by_slug.setdefault(slug(f), []).append(f)
    found = [f for s in match_names(key, sorted(by_slug, key=len)) for f in by_slug[s]]
    return [f"{f}/*" for f in found[:MAX_FOLDERS]]


def _lines(topic: Topic) -> dict[str, str]:
    """Visible lines of a page, keyed by their words so markup, spacing and step numbers do not count."""
    out = {}
    for line in strip_html(topic.body).split("\n"):
        line = _STEP.sub("", line)
        if _NAV.fullmatch(line):
            continue
        key = " ".join(slug(w) for w in line.split()).strip()
        if key:
            out.setdefault(key, " ".join(line.split()))
    return out


def _hits(text: str, terms: list[str]) -> int:
    # A crude stem: "reservations" should find "reservation", "limits" should find "limit".
    text = text.lower()
    return sum((t[:-1] if len(t) > 4 else t) in text for t in terms)


def _cut(lines: list[str], terms: list[str], room: int) -> list[str]:
    """The lines that fit, best matches first, back in page order."""
    order = sorted(range(len(lines)), key=lambda i: -_hits(lines[i], terms))
    kept = []
    for i in order:
        line = lines[i][:room]
        if not line:
            break
        kept.append((i, line))
        room -= len(line)
    return [line for _, line in sorted(kept)]


def compare_pages(
    docs: Path,
    products: dict[str, Product],
    product: str,
    from_family: str,
    to_family: str,
    query: str | None = None,
    limit: int = 4,
) -> Comparison | None:
    """None when no docs folder fits the product name."""
    refs = [resolve_ref(docs, f) for f in (from_family, to_family)]
    if None in refs:
        return None
    old, new = (list_blobs(docs, ref) for ref in refs)
    globs = find_folders(set(old) | set(new), products, product)
    if not globs:
        return None
    old, new = (
        {p: oid for p, oid in side.items() if any(fnmatchcase(p, g) for g in globs)}
        for side in (old, new)
    )
    # Pages that only moved or got a new file name keep the same blob or the same title.
    pairs = {p: p for p in old.keys() & new.keys() if old[p] != new[p]}
    gone, fresh = sorted(old.keys() - new.keys()), sorted(new.keys() - old.keys())
    same_blob = {old[p] for p in gone} & {new[p] for p in fresh}
    gone = [p for p in gone if old[p] not in same_blob]
    fresh = [p for p in fresh if new[p] not in same_blob]

    texts = read_blobs(docs, [old[p] for p in [*pairs, *gone]] + [new[p] for p in [*pairs, *fresh]])
    olds = {p: parse_topic(p, texts.get(old[p], ""), from_family) for p in [*pairs, *gone][:MAX_FILES]}
    news = {p: parse_topic(p, texts.get(new[p], ""), to_family) for p in [*pairs, *fresh][:MAX_FILES]}
    by_title = {olds[p].title: p for p in gone if p in olds}
    for p in fresh:
        if p in news and news[p].title in by_title:
            pairs[p] = by_title.pop(news[p].title)
    gone = [p for p in gone if p not in pairs.values()]
    fresh = [p for p in fresh if p not in pairs]

    terms = query_terms(query, frozenset({from_family, to_family})) if query and query.strip() else []
    scored: list[tuple[float, PageChange]] = []
    changed = 0
    candidates = [(pairs[p], p) for p in pairs] + [(p, None) for p in gone] + [(None, p) for p in fresh]
    for before, after in candidates:
        a, b = olds.get(before), news.get(after)
        if (before and a is None) or (after and b is None):
            continue
        la, lb = _lines(a) if a else {}, _lines(b) if b else {}
        was = [v for k, v in la.items() if k not in lb]
        now = [v for k, v in lb.items() if k not in la]
        if not was and not now:
            continue
        changed += bool(a and b)
        if not terms:
            continue
        title = (b or a).title
        in_lines, anywhere = _hits(" ".join(was + now), terms), _hits(" ".join([title, *was, *now]), terms)
        if not in_lines or 2 * anywhere < len(terms):
            continue
        best_line = max(_hits(line, terms) for line in was + now)
        room = MAX_PAGE_CHARS // 2 if a and b else MAX_PAGE_CHARS // 3
        scored.append((
            anywhere + 0.5 * _hits(title, terms) + 0.5 * best_line,
            PageChange(
                title, "changed" if a and b else "added" if b else "removed",
                a.link if a else "", b.link if b else "",
                _cut(was, terms, room), _cut(now, terms, room),
            ),
        ))
    scored.sort(key=lambda s: -s[0])
    folders = [g.removeprefix("markdown/").removesuffix("/*") for g in globs]
    return Comparison(folders, changed, len(fresh), len(gone), [c for _, c in scored[:limit]])
