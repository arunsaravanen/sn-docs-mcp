"""Read-only access to a git clone of the docs. Never writes to the clone."""
from __future__ import annotations

import subprocess
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path


EXCLUDED_FAMILIES = frozenset({"main", "nofamily", "other", "store"})


class DocsError(Exception):
    """A plain-sentence error that is safe to show to the model."""


@dataclass(frozen=True)
class Family:
    name: str
    ref: str
    commit: str
    date: str


def _check(docs: Path) -> None:
    docs = Path(docs)
    if not docs.is_dir() or not ((docs / ".git").exists() or (docs / "objects").is_dir()):
        raise DocsError(
            f"Docs clone not found at {docs}. Set SN_DOCS to your ServiceNowDocs folder."
        )


def _run(docs: Path, *args: str) -> subprocess.CompletedProcess:
    _check(docs)
    return subprocess.run(
        ["git", "-C", str(docs), *args], capture_output=True, stdin=subprocess.DEVNULL, check=False
    )


def _out(docs: Path, *args: str) -> str:
    r = _run(docs, *args)
    if r.returncode != 0:
        raise DocsError("Git could not read the docs clone.")
    return r.stdout.decode("utf-8", errors="replace")


def resolve_ref(docs: Path, family: str) -> str | None:
    for ref in (f"origin/{family}", family):
        full = f"refs/remotes/{ref}" if ref.startswith("origin/") else f"refs/heads/{ref}"
        r = _run(docs, "rev-parse", "--verify", "--quiet", full)
        if r.returncode == 0:
            return ref
    return None


def commit_of(docs: Path, ref: str) -> str:
    return _out(docs, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()


def list_families(docs: Path) -> list[Family]:
    out = _out(
        docs, "for-each-ref", "--format=%(refname) %(objectname)",
        "refs/remotes/origin", "refs/heads",
    )
    remote: dict[str, str] = {}
    local: dict[str, str] = {}
    for line in out.splitlines():
        refname, _, oid = line.partition(" ")
        if refname.startswith("refs/remotes/origin/"):
            name = refname[len("refs/remotes/origin/"):]
            if name != "HEAD":
                remote[name] = oid
        elif refname.startswith("refs/heads/"):
            local[refname[len("refs/heads/"):]] = oid
    families = []
    for name in sorted(set(remote) | set(local)):
        if name in remote:
            ref, oid = f"origin/{name}", remote[name]
        else:
            ref, oid = name, local[name]
        date = _out(docs, "log", "-1", "--format=%cI", oid).strip()
        families.append(Family(name, ref, oid, date))
    return families


def release_families(docs: Path) -> list[Family]:
    return [f for f in list_families(docs) if f.name not in EXCLUDED_FAMILIES]


def list_blobs(docs: Path, ref: str, prefix: str = "markdown/") -> dict[str, str]:
    """Path to object id for each .md blob; equal ids mean equal text."""
    r = _run(docs, "ls-tree", "-r", "-z", ref, "--", prefix)
    if r.returncode != 0:
        raise DocsError(f"Git could not list {ref} in the docs clone.")
    blobs: dict[str, str] = {}
    for rec in r.stdout.split(b"\0"):
        if not rec:
            continue
        meta, _, raw_path = rec.partition(b"\t")
        path = raw_path.decode("utf-8", errors="replace")
        parts = meta.split()
        if len(parts) == 3 and parts[1] == b"blob" and path.endswith(".md"):
            blobs[path] = parts[2].decode()
    return blobs


def _iter_blobs(docs: Path, oids: Iterable[str]) -> Iterator[tuple[str, str]]:
    """Yield (object id, text), streaming through one cat-file process."""
    proc = subprocess.Popen(
        ["git", "-C", str(docs), "cat-file", "--batch"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    try:
        assert proc.stdin is not None and proc.stdout is not None
        for oid in oids:
            proc.stdin.write(oid.encode() + b"\n")
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            if len(header) != 3 or header[1] != b"blob":
                continue
            size = int(header[2])
            data = proc.stdout.read(size)
            proc.stdout.read(1)  # trailing newline
            yield oid, data.decode("utf-8", errors="replace")
    finally:
        if proc.stdin:
            proc.stdin.close()
        if proc.stdout:
            proc.stdout.close()
        proc.wait()


def read_blobs(docs: Path, oids: Iterable[str]) -> dict[str, str]:
    return dict(_iter_blobs(docs, dict.fromkeys(oids)))


def iter_markdown(
    docs: Path, ref: str, prefix: str = "markdown/"
) -> Iterator[tuple[str, str]]:
    """Yield (path, text) for each .md blob."""
    by_oid: dict[str, list[str]] = {}
    for path, oid in list_blobs(docs, ref, prefix).items():
        by_oid.setdefault(oid, []).append(path)
    if not by_oid:
        return
    for oid, text in _iter_blobs(docs, by_oid):
        for path in by_oid[oid]:
            yield path, text


def read_file(docs: Path, ref: str, path: str) -> str | None:
    r = _run(docs, "show", f"{ref}:{path}")
    if r.returncode != 0:
        return None
    return r.stdout.decode("utf-8", errors="replace")


def list_dir(docs: Path, ref: str, path: str) -> list[str]:
    r = _run(docs, "ls-tree", "--name-only", "-z", ref, "--", f"{path.rstrip('/')}/")
    if r.returncode != 0:
        return []
    names = [p.decode("utf-8", errors="replace") for p in r.stdout.split(b"\0") if p]
    return [n.rsplit("/", 1)[-1] for n in names]
