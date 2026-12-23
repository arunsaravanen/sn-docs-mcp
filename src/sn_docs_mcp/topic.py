"""Parse a docs topic: front matter, title, link and body."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass

import yaml

GITHUB_BLOB = "https://github.com/ServiceNow/ServiceNowDocs/blob"


@dataclass(frozen=True)
class Topic:
    path: str
    title: str
    description: str
    topic_type: str
    release: str
    link: str
    body: str


def _split_front_matter(text: str) -> tuple[dict, str]:
    lines = text.split("\n")
    if not lines or lines[0].rstrip() != "---":
        return {}, text
    for i in range(1, len(lines)):
        if lines[i].rstrip() == "---":
            block = "\n".join(lines[1:i])
            body = "\n".join(lines[i + 1:])
            try:
                meta = yaml.safe_load(block)
            except (yaml.YAMLError, ValueError):
                meta = {}
            return (meta if isinstance(meta, dict) else {}), body
    return {}, text


def _unescape(title: str) -> str:
    for esc in ("\\(", "\\)", "\\_"):
        title = title.replace(esc, esc[1])
    return title


def _str(value) -> str:
    return "" if value is None else str(value).strip()


def link_for(meta: dict, family: str, path: str) -> str:
    canonical = _str(meta.get("canonical_url")).replace("\\", "")  # the docs escape _ even in links
    return canonical or f"{GITHUB_BLOB}/{family}/{path}"


def parse_topic(path: str, text: str, family: str) -> Topic:
    meta, body = _split_front_matter(text)
    title = _str(meta.get("title"))
    if not title:
        for line in body.split("\n"):
            if line.startswith("# "):
                title = line[2:].strip()
                break
    if not title:
        title = path.rsplit("/", 1)[-1].removesuffix(".md")
    return Topic(
        path=path,
        title=_unescape(title),
        description=_str(meta.get("description")),
        topic_type=_str(meta.get("topic_type")),
        release=_str(meta.get("release")),
        link=link_for(meta, family, path),
        body=body.lstrip("\n"),
    )


_BLOCK_TAG = re.compile(r"</?(?:p|br|li|ul|ol|tr|table|thead|tbody|div|h[1-6])\b[^>]*>", re.I)
_CELL_OPEN = re.compile(r"<t[dh]\b[^>]*>", re.I)
_TAG = re.compile(r"</?[A-Za-z!][^>]*>")
_SPACES = re.compile(r"[ \t]+")
_BLANKS = re.compile(r"\n\s*\n(?:\s*\n)*")


def strip_html(text: str) -> str:
    """Remove tags without gluing words: blocks and rows break lines, cells get ' | '."""
    text = _BLOCK_TAG.sub("\n", text)
    text = _CELL_OPEN.sub(" | ", text)
    text = _TAG.sub(" ", text)
    text = html.unescape(text).replace("\xa0", " ")
    lines = []
    for line in text.split("\n"):
        line = _SPACES.sub(" ", line).strip()
        if line.startswith("| "):
            line = line[2:].lstrip()
        elif line == "|":
            line = ""
        lines.append(line)
    return _BLANKS.sub("\n\n", "\n".join(lines)).strip()


def has_term(lowered: str, term: str) -> bool:
    """A crude stem: "limits" finds "limit", and "policies" finds "policy"."""
    if len(term) > 4 and term.endswith("ies"):
        term = term[:-3]
    elif len(term) > 3 and term.endswith("s") and not term.endswith("ss"):
        term = term[:-1]
    return term in lowered


def passages(body: str, terms: list[str], max_chars: int) -> str:
    """The parts of a long page that have the terms, in page order, with gaps marked."""
    parts: list[str] = []
    header: dict[int, int] = {}  # a row of a long table points at the table's first row
    for block in body.split("\n\n"):
        if len(block) <= max_chars // 4:
            parts.append(block)
            continue
        first = len(parts)
        for line in block.split("\n"):
            header[len(parts)] = first
            parts.append(line[:max_chars])
    lower = [p.lower() for p in parts]
    # A word on every line says little, so each word counts for less the more parts have it.
    weight = {t: 1 / (1 + sum(has_term(p, t) for p in lower)) for t in terms}
    score = [sum(w for t, w in weight.items() if has_term(p, t)) for p in lower]
    kept: set[int] = set()
    room = max_chars
    for i in sorted(range(len(parts)), key=lambda i: -score[i]):
        if not score[i] or room <= 0:
            break
        for j in (i, header.get(i, i), i - 1, i + 1):  # the heading above and the line below usually finish the thought
            if 0 <= j < len(parts) and j not in kept and len(parts[j]) <= room:
                kept.add(j)
                room -= len(parts[j]) + 2
    out: list[str] = []
    last = -1
    for i in sorted(kept):
        if i != last + 1:
            out.append("[...]")
        out.append(parts[i])
        last = i
    return "\n\n".join(out)
