"""Per-family SQLite FTS5 index: build, freshness and search."""
from __future__ import annotations

import fcntl
import os
import re
import sqlite3
import sys
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from .config import Config
from .gitdocs import DocsError, commit_of, iter_markdown, release_families, resolve_ref
from .topic import parse_topic, strip_html

Status = Literal["ready", "stale", "building", "missing"]

STALE_NOTE = "Results may be one docs fetch behind; the index is rebuilding."
BATCH = 1000
SCHEMA_VERSION = "3"  # bump when the stored text or table layout changes

_SCHEMA = (
    "CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)",
    "CREATE VIRTUAL TABLE docs USING fts5("
    "path UNINDEXED, title, description, body, topic_type UNINDEXED, link UNINDEXED, "
    "tokenize='porter unicode61')",
)

# Rank first on rowids alone: cutting a snippet for every candidate made long questions take seconds.
_RANK = "SELECT rowid, bm25(docs, 0, 10, 4, 1) AS score FROM docs WHERE docs MATCH ?"
_ORDER = " ORDER BY score LIMIT ?"
CANDIDATES = 50  # topics ranked again by how many of the words they have
_FETCH = (
    "SELECT title, topic_type, snippet(docs, 3, '', '', '...', 20), path, link "
    "FROM docs WHERE docs MATCH ? AND rowid = ?"
)
# Combined release note pages repeat everything and crowd out the page that answers the question.
# what_changed reads them; search leaves them out unless the product filter asks for them.
_DELTA = "markdown/delta-"

# Words that carry the grammar of a question, not its subject. Leave out words that also name
# products or records: change, release, now, it, use. "Change management" is not "management".
_STOP = frozenset(
    "a about after again all already also am an and any are as at be been before being but by can "
    "could did do does doing don during each else ever every for from get gets "
    "give gives had has have having here how i if in into is its just kind let like ll long many "
    "may me might much must my need needs no not of on once one only or our out over per please "
    "re s say says should so some still t tell than that the their them then there these they this "
    "those through to too under until up us ve versus via vs want wants was we were "
    "what when where whether which while who whom whose why will with within without won would yes "
    "yet you your servicenow".split()
)
MAX_COVERAGE_WORDS = 8  # a longer query is a sentence, where a missing word means little

_NON_WORD = re.compile(r"\W+")


class IndexBuilding(Exception):
    """No index exists yet for a family; a build has been started."""

    def __init__(self, family: str):
        self.family = family
        super().__init__(
            f"Building the {family} index for the first time, ask again in about 2 minutes."
        )


@dataclass(frozen=True)
class Hit:
    title: str
    topic_type: str
    snippet: str
    path: str
    link: str


def db_path(cfg: Config, family: str) -> Path:
    return Path(cfg.cache_dir) / f"{family.replace('/', '_')}.db"


def _ref(cfg: Config, family: str) -> str:
    ref = resolve_ref(cfg.docs_dir, family)
    if ref is None:
        known = ", ".join(f.name for f in release_families(cfg.docs_dir))
        raise DocsError(f"Unknown release family '{family}'. Known: {known}.")
    return ref


def build_index(cfg: Config, family: str) -> Path:
    """Build the family index synchronously and swap it into place atomically."""
    ref = _ref(cfg, family)
    final = db_path(cfg, family)
    final.parent.mkdir(parents=True, exist_ok=True)
    # One builder per family across processes: the CLI and a server thread share the tmp name.
    with open(final.with_name(final.name + ".lock"), "a+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            _build_locked(cfg, family, ref, final)
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    return final


def _fsync(path: Path) -> None:
    fd = os.open(path, os.O_RDWR)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _build_locked(cfg: Config, family: str, ref: str, final: Path) -> None:
    commit = commit_of(cfg.docs_dir, ref)  # read under the lock so a queued build uses the newest commit
    if final.exists() and _is_current(final, commit):
        return  # another process built this commit while we waited for the lock
    tmp = final.with_name(final.name + ".tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    try:
        con.execute("PRAGMA journal_mode=OFF")
        con.execute("PRAGMA synchronous=OFF")
        for stmt in _SCHEMA:
            con.execute(stmt)
        con.execute("BEGIN")
        insert = "INSERT INTO docs(path, title, description, body, topic_type, link) VALUES (?, ?, ?, ?, ?, ?)"
        rows: list[tuple[str, ...]] = []
        for path, text in iter_markdown(cfg.docs_dir, ref):
            try:
                t = parse_topic(path, text, family)
            except Exception:
                continue
            rows.append(
                (t.path, t.title, t.description, strip_html(t.body), t.topic_type, t.link)
            )
            if len(rows) >= BATCH:
                con.executemany(insert, rows)
                rows.clear()
        if rows:
            con.executemany(insert, rows)
        built_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        con.executemany(
            "INSERT INTO meta(key, value) VALUES (?, ?)",
            [("commit", commit), ("schema", SCHEMA_VERSION), ("built_at", built_at)],
        )
        con.execute("COMMIT")
        con.close()
        _fsync(tmp)
        os.replace(tmp, final)
    except BaseException:
        con.close()
        tmp.unlink(missing_ok=True)
        raise


def _connect_ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def _stored_commit(path: Path) -> str | None:
    try:
        con = _connect_ro(path)
    except sqlite3.Error:
        return None
    try:
        row = con.execute("SELECT value FROM meta WHERE key = 'commit'").fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None
    finally:
        con.close()


def _is_current(path: Path, commit: str) -> bool:
    """True when the index at path was built from commit with the current schema."""
    try:
        con = _connect_ro(path)
    except sqlite3.Error:
        return False
    try:
        meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
    except sqlite3.Error:
        return False
    finally:
        con.close()
    return meta.get("commit") == commit and meta.get("schema") == SCHEMA_VERSION


def query_terms(query: str, families: frozenset[str] = frozenset()) -> list[str]:
    """The words worth searching for: no question grammar, no release names, no repeats."""
    tokens = [t.lower() for t in _NON_WORD.split(query or "") if t]
    if not tokens:
        raise ValueError("Give a few words to search for.")
    kept = [t for t in tokens if t not in _STOP and t not in families]
    return list(dict.fromkeys(kept or tokens))


def _quote(term: str) -> str:
    return f'"{term}"'


def _having(con: sqlite3.Connection, terms: list[str], rowids: list[int]) -> dict[str, set[int]]:
    """For each term, which of these topics have it."""
    marks = ",".join("?" * len(rowids))
    sql = f"SELECT rowid FROM docs WHERE docs MATCH ? AND rowid IN ({marks})"
    return {t: {r[0] for r in con.execute(sql, [_quote(t), *rowids])} for t in terms}


def _weak_note(having: dict[str, set[int]], rowids: list[int]) -> str:
    """A warning when no returned topic has all the words, naming the ones none of them has."""
    shown = set(rowids)
    if not shown or shown.intersection(*having.values()):
        return ""
    nowhere = [t for t, ids in having.items() if not ids & shown]
    detail = f" Not in any of them: {', '.join(nowhere)}." if nowhere else ""
    return (
        f"Weak match: no result has all of your words.{detail} "
        "Read the pages before you answer; the docs may not cover this."
    )


def _short_reason(error: Exception) -> str:
    text = str(error).strip().splitlines()[0].strip() if str(error).strip() else ""
    text = text.rstrip(".").strip()
    if len(text) > 160:
        text = text[:157].rstrip() + "..."
    return text or type(error).__name__


class IndexManager:
    """Keeps one index per family fresh, rebuilding in a background thread."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._lock = threading.Lock()
        self._threads: dict[str, threading.Thread] = {}
        self._errors: dict[str, Exception] = {}
        self._families: frozenset[str] | None = None

    def _family_names(self) -> frozenset[str]:
        if self._families is None:  # reading the dates costs one git call per branch
            self._families = frozenset(f.name for f in release_families(self.cfg.docs_dir))
        return self._families

    def _building(self, family: str) -> bool:
        t = self._threads.get(family)
        return t is not None and t.is_alive()

    def _disk_status(self, family: str) -> Status:
        commit = commit_of(self.cfg.docs_dir, _ref(self.cfg, family))
        path = db_path(self.cfg, family)
        if not path.exists():
            return "missing"
        if _stored_commit(path) is None:
            return "missing"
        return "ready" if _is_current(path, commit) else "stale"

    def status(self, family: str) -> Status:
        disk = self._disk_status(family)
        if self._building(family):
            return "building"
        return disk

    def ensure(self, family: str) -> Status:
        """Start a background rebuild when the index is missing or stale; never blocks."""
        disk = self._disk_status(family)
        with self._lock:
            if self._building(family):
                return "building"
            if disk == "ready":
                return "ready"
            thread = threading.Thread(
                target=self._run, args=(family,), name=f"sn-docs-index-{family}", daemon=True
            )
            self._threads[family] = thread
            thread.start()
            return "building"

    def _run(self, family: str) -> None:
        try:
            build_index(self.cfg, family)
            self._errors.pop(family, None)
        except Exception as e:  # keep the server alive; report on the next search
            self._errors[family] = e
            print(f"sn-docs-mcp: building the {family} index failed: {e}", file=sys.stderr)

    def wait(self, family: str, timeout: float | None = None) -> None:
        with self._lock:
            thread = self._threads.get(family)
        if thread is not None:
            thread.join(timeout)

    def search(
        self,
        family: str,
        query: str,
        globs: list[str] | None = None,
        topic_type: str | None = None,
        limit: int = 8,
    ) -> tuple[list[Hit], str]:
        terms = query_terms(query, self._family_names())
        previous_error = self._errors.get(family)
        state = self.ensure(family)
        path = db_path(self.cfg, family)
        if not path.exists():
            if isinstance(previous_error, DocsError):
                raise DocsError(str(previous_error))
            if previous_error is not None:
                raise DocsError(
                    f"Building the {family} index failed: {_short_reason(previous_error)}."
                )
            raise IndexBuilding(family)
        notes = [] if state == "ready" else [STALE_NOTE]
        sql = _RANK
        params: list[object] = []
        if globs:
            sql += " AND (" + " OR ".join("path GLOB ?" for _ in globs) + ")"
            params += globs
        if not any(g.startswith(_DELTA) for g in globs or []):
            sql += " AND path NOT GLOB ?"
            params.append(f"{_DELTA}*")
        if topic_type:
            sql += " AND topic_type = ?"
            params.append(topic_type)
        expr = " OR ".join(_quote(t) for t in terms)
        con = _connect_ro(path)
        try:
            limit = max(1, int(limit))
            ranked = con.execute(
                sql + _ORDER, [expr, *params, max(limit, CANDIDATES)]
            ).fetchall()
            weak = ""
            rowids = [r[0] for r in ranked[:limit]]
            if ranked and 1 < len(terms) <= MAX_COVERAGE_WORDS:
                having = _having(con, terms, [r[0] for r in ranked])
                # bm25 is negative, so a topic with more of the words gets a lower, better score.
                ranked.sort(key=lambda r: r[1] * sum(r[0] in ids for ids in having.values()))
                rowids = [r[0] for r in ranked[:limit]]
                weak = _weak_note(having, rowids)
            hits = [Hit(*con.execute(_FETCH, (expr, rowid)).fetchone()) for rowid in rowids]
        finally:
            con.close()
        if weak:
            notes.insert(0, weak)
        return hits, " ".join(notes)
