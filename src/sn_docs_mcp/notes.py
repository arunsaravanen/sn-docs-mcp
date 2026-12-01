"""Search the owner's notes folder (markdown with YAML front matter)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml


class NotesError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class NoteHit:
    title: str
    product: str
    type: str
    release: str
    public: bool
    path: str
    sources: list[str]
    snippet: str
    score: int


def _parse(text: str) -> tuple[dict, str]:
    lines = text.split("\n")
    if not lines or lines[0].rstrip() != "---":
        return {}, text
    for i in range(1, len(lines)):
        if lines[i].rstrip() == "---":
            try:
                meta = yaml.safe_load("\n".join(lines[1:i]))
            except yaml.YAMLError:
                return {}, text
            return (meta if isinstance(meta, dict) else {}), "\n".join(lines[i + 1:])
    return {}, text


def _s(value) -> str:
    return "" if value is None else str(value).strip()


def _snippet(body: str, words: list[str]) -> str:
    low = body.lower()
    pos = [low.find(w) for w in words if w in low]
    if not pos:
        return ""
    at = min(pos)
    start = max(0, at - 80)
    return re.sub(r"\s+", " ", body[start:start + 200]).strip()


def _eq(value: str, wanted: str | None) -> bool:
    return wanted is None or value.lower() == wanted.strip().lower()


def search_notes(
    notes_dir: Path | None,
    query: str,
    product: str | None = None,
    release: str | None = None,
    type: str | None = None,
    limit: int = 5,
) -> list[NoteHit]:
    if notes_dir is None:
        raise NotesError("Set SN_NOTES to your notes folder to search notes.")
    root = Path(notes_dir)
    if not root.is_dir():
        raise NotesError("The notes folder does not exist.")
    words = [w for w in query.lower().split() if w]
    if not words:
        return []
    hits: list[NoteHit] = []
    for p in sorted(root.rglob("*.md")):
        if p.name == "INDEX.md":
            continue
        try:
            meta, body = _parse(p.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        title = _s(meta.get("title"))
        if not title:
            continue
        prod, rel, typ = _s(meta.get("product")), _s(meta.get("release")), _s(meta.get("type"))
        if not (_eq(prod, product) and _eq(rel, release) and _eq(typ, type)):
            continue
        tl, bl = title.lower(), body.lower()
        score = sum(3 for w in words if w in tl) + sum(bl.count(w) for w in words)
        if score == 0:
            continue
        src = meta.get("sources")
        sources = [_s(x) for x in src if _s(x)] if isinstance(src, list) else []
        hits.append(
            NoteHit(
                title=title, product=prod, type=typ, release=rel,
                public=meta.get("public") is True,
                path=p.relative_to(root).as_posix(),
                sources=sources, snippet=_snippet(body, words), score=score,
            )
        )
    hits.sort(key=lambda h: (-h.score, h.title))
    return hits[: max(limit, 0)]
