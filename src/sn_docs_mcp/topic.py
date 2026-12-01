"""Parse a docs topic: front matter, title, link and body."""
from __future__ import annotations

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
    canonical = _str(meta.get("canonical_url"))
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


_TAG = re.compile(r"<[^>]+>")
_BLANKS = re.compile(r"\n\s*\n(?:\s*\n)*")


def strip_html(text: str) -> str:
    text = _TAG.sub("", text)
    return _BLANKS.sub("\n\n", text).strip()
