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
from sn_docs_mcp.topic import Topic, has_term, parse_topic, strip_html

_STEP = re.compile(r"^\d+\.\s+")
_TITLE = re.compile(r"^title: *(.+)$", re.M)
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_MARKUP = re.compile(r"[*`#|\\]")
_NAV = re.compile(r"\[[^\]]*\]\([^)]*\)")  # a line that is only a link to a related page

MAX_FOLDERS = 3
MAX_PARSED = 200  # pages compared line by line, after a quick look at all of them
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
    more_folders: int  # folders that also fit the name but were not compared
    changed: int
    added: int
    removed: int
    pages: list[PageChange]  # best matches for the query, empty without one


def find_folders(paths: set[str], products: dict[str, Product], name: str) -> tuple[list[str], int]:
    """Globs for the docs folders a product name, key or folder path means, and how many were left out."""
    key = name.lower().strip().strip("/").removeprefix("markdown/")
    if key in products:
        return path_globs(products[key]), 0
    folders = {p.rsplit("/", 1)[0] for p in paths} - {"markdown"}
    folders = {f for f in folders if not f.startswith("markdown/delta-")}
    if f"markdown/{key}" in folders:
        return [f"markdown/{key}/*"], 0
    by_slug: dict[str, list[str]] = {}
    for f in sorted(folders):
        by_slug.setdefault(slug(f), []).append(f)
    found = [f for s in match_names(key, sorted(by_slug, key=len)) for f in by_slug[s]]
    return [f"{f}/*" for f in found[:MAX_FOLDERS]], max(0, len(found) - MAX_FOLDERS)


def _key(line: str) -> str:
    """What a reader sees of a line: names, numbers and punctuation stay, markup goes."""
    return " ".join(_MARKUP.sub("", _LINK.sub(r"\1", line)).lower().split()).rstrip(" .,;:")


def _lines(topic: Topic) -> dict[str, str]:
    """Visible lines of a page, keyed so that markup, spacing and step numbers do not count."""
    out = {}
    for line in strip_html(topic.body).split("\n"):
        line = _STEP.sub("", line)
        if _NAV.fullmatch(line):
            continue
        key = _key(line)
        if key:
            out.setdefault(key, " ".join(line.split()))
    return out


def _hits(text: str, terms: list[str]) -> int:
    text = text.lower()
    return sum(has_term(text, t) for t in terms)


def _title(raw: str) -> str:
    found = _TITLE.search(raw[:2000])
    return found.group(1).strip().strip("\"'") if found else ""


def _rough(before: str, after: str, terms: list[str]) -> int:
    """Terms in the title or in raw lines that differ: a cheap first look at a pair of pages."""
    a, b = set(before.split("\n")), set(after.split("\n"))
    return _hits("\n".join([_title(after or before), *(a ^ b)]), terms)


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
    globs, more = find_folders(set(old) | set(new), products, product)
    if not globs:
        return None
    old, new = (
        {p: oid for p, oid in side.items() if any(fnmatchcase(p, g) for g in globs)}
        for side in (old, new)
    )
    # Pages that only moved or got a new file name keep the same blob or the same title.
    pairs = {p: p for p in sorted(old.keys() & new.keys()) if old[p] != new[p]}
    gone, fresh = sorted(old.keys() - new.keys()), sorted(new.keys() - old.keys())
    same_blob = {old[p] for p in gone} & {new[p] for p in fresh}
    gone = [p for p in gone if old[p] not in same_blob]
    fresh = [p for p in fresh if new[p] not in same_blob]

    pair_oids = [oid for p in pairs for oid in (old[p], new[p])] if query else []
    texts = read_blobs(docs, [*pair_oids, *(old[p] for p in gone), *(new[p] for p in fresh)])
    by_title = {_title(texts.get(old[p], "")): p for p in gone}
    by_title.pop("", None)
    for p in fresh:
        if before := by_title.pop(_title(texts.get(new[p], "")), None):
            pairs[p] = before
    moved = set(pairs.values())
    gone = [p for p in gone if p not in moved]
    fresh = [p for p in fresh if p not in pairs]

    folders = [g.removeprefix("markdown/").removesuffix("/*") for g in globs]
    counts = (folders, more, len(pairs), len(fresh), len(gone))
    terms = query_terms(query, frozenset({from_family, to_family})) if query else []
    if not terms:
        return Comparison(*counts, [])

    def raw(before: str | None, after: str | None) -> tuple[str, str]:
        return (texts.get(old[before], "") if before else "", texts.get(new[after], "") if after else "")

    candidates = [(pairs[p], p) for p in sorted(pairs)] + [(p, None) for p in gone] + [(None, p) for p in fresh]
    rough = [(_rough(*raw(*c), terms), i) for i, c in enumerate(candidates)]
    rough = sorted((r for r in rough if 2 * r[0] >= len(terms)), key=lambda r: (-r[0], r[1]))
    scored: list[tuple[float, PageChange]] = []
    for _, i in rough[:MAX_PARSED]:
        before, after = candidates[i]
        raw_a, raw_b = raw(before, after)
        a = parse_topic(before, raw_a, from_family) if before else None
        b = parse_topic(after, raw_b, to_family) if after else None
        la, lb = _lines(a) if a else {}, _lines(b) if b else {}
        was = [v for k, v in la.items() if k not in lb]
        now = [v for k, v in lb.items() if k not in la]
        if not was and not now:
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
    return Comparison(*counts, [c for _, c in scored[:limit]])
