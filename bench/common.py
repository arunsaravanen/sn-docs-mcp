"""Shared pieces: pinned docs, the question file and calls to the real server tools."""
from __future__ import annotations

import asyncio
import json
import subprocess
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

from sn_docs_mcp.config import Config
from sn_docs_mcp.gitdocs import read_file
from sn_docs_mcp.index import build_index
from sn_docs_mcp.server import build_server

from textnorm import has_sealed, words

HERE = Path(__file__).resolve().parent
LOCK = json.loads((HERE / "docs.lock.json").read_text(encoding="utf-8"))
QUESTIONS = HERE / "questions.jsonl"
DEFAULT_HOME = Path("~/.cache/sn-docs-mcp-bench").expanduser()


def load_questions(split: str = "all") -> list[dict]:
    lines = QUESTIONS.read_text(encoding="utf-8").splitlines()
    rows = [json.loads(ln) for ln in lines if ln.strip()]
    return [q for q in rows if split in ("all", q["split"])]


def _git(docs: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(docs), *args], capture_output=True, text=True)


def ensure_docs(docs: Path) -> None:
    """Put the pinned commits in a private clone. Your own docs clone is never touched."""
    docs.mkdir(parents=True, exist_ok=True)
    if not (docs / ".git").exists():
        subprocess.run(["git", "init", "-q", str(docs)], check=True)
        _git(docs, "remote", "add", "origin", LOCK["repo"])
    for family, sha in LOCK["families"].items():
        ref = f"refs/remotes/origin/{family}"
        if _git(docs, "rev-parse", "--verify", "--quiet", ref).stdout.strip() == sha:
            continue
        print(f"fetching {family} docs at {sha[:7]}", flush=True)
        r = _git(docs, "fetch", "-q", "--depth", "1", "origin", f"+{sha}:{ref}")
        if r.returncode:
            raise SystemExit(f"Could not fetch {family} at {sha}: {r.stderr.strip()}")


def setup(home: Path) -> Config:
    """Pinned docs plus one index per family, both cached under home."""
    cfg = Config(home / "docs", home / "index", None, None)
    ensure_docs(cfg.docs_dir)
    with ProcessPoolExecutor(max_workers=4) as pool:
        list(pool.map(build_index, [cfg] * len(LOCK["families"]), LOCK["families"]))
    return cfg


class Tools:
    """The server's own tools, called the way an MCP client calls them."""

    def __init__(self, cfg: Config):
        self._server = build_server(cfg)

    def call(self, name: str, **args) -> str:
        res = asyncio.run(self._server.call_tool(name, args))
        content = getattr(res, "content", None) or (res[0] if isinstance(res, tuple) else res)
        return "".join(c.text for c in content if hasattr(c, "text"))


class Pages:
    """Normalized page text at the pinned commits."""

    def __init__(self, cfg: Config):
        self._docs = cfg.docs_dir

    @lru_cache(maxsize=4096)
    def words(self, family: str, path: str) -> list[str]:
        text = read_file(self._docs, f"origin/{family}", path)
        return words(text) if text is not None else []

    def proves(self, family: str, path: str, sealed: dict) -> bool:
        return has_sealed(self.words(family, path), sealed)
