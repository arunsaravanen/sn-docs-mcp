"""One normal form for docs text, quotes and answers, so matching ignores markup and case."""
from __future__ import annotations

import hashlib
import re

from sn_docs_mcp.topic import strip_html

_LINK = re.compile(r"\[([^\]\[]*)\]\([^)\s]*(?:\s+\"[^\"]*\")?\)")
_WORD = re.compile(r"\w+")


def words(text: str) -> list[str]:
    """Lower-case words of the text a reader sees: no tags, no link targets, no punctuation."""
    text = _LINK.sub(r"\1", text.replace("\\", ""))
    text = strip_html(text).replace("_", " _ ")
    return _WORD.findall(text.lower().replace(" _ ", "_"))


def norm(text: str) -> str:
    return " ".join(words(text))


def contains(haystack_norm: str, phrase: str) -> bool:
    """True when the phrase appears in already normalized text on word boundaries."""
    p = norm(phrase)
    return bool(p) and f" {p} " in f" {haystack_norm} "


def seal(quote: str) -> dict:
    """A quote as a word count and a hash: checkable against the docs, ships no docs text."""
    w = words(quote)
    return {"words": len(w), "sha256": hashlib.sha256(" ".join(w).encode()).hexdigest()}


def has_sealed(haystack_words: list[str], sealed: dict) -> bool:
    n, want = sealed["words"], sealed["sha256"]
    return any(
        hashlib.sha256(" ".join(haystack_words[i:i + n]).encode()).hexdigest() == want
        for i in range(len(haystack_words) - n + 1)
    )
