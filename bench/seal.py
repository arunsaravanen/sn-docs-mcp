"""Turn raw questions (with verbatim quotes) into questions.jsonl (with hashes, no docs text).

usage: uv run python bench/seal.py RAW.jsonl [RAW.jsonl ...]
The raw files stay out of the repo, because the docs text belongs to ServiceNow.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from common import QUESTIONS
from textnorm import seal

KINDS = ("lookup", "compare", "changed", "trap")
DEV_SHARE = 0.4


def main(paths: list[str]) -> int:
    if not paths:
        print(__doc__)
        return 2
    rows = [
        json.loads(ln)
        for p in paths for ln in Path(p).read_text(encoding="utf-8").splitlines() if ln.strip()
    ]
    out = []
    for kind in KINDS:
        # Split by a hash of the id, before any result is seen: dev is for fixing, test for reporting.
        group = [q for q in rows if q["kind"] == kind]
        group.sort(key=lambda q: hashlib.sha256(q["id"].encode()).hexdigest())
        for i, q in enumerate(group):
            q["split"] = "dev" if i < round(len(group) * DEV_SHARE) else "test"
            for e in q.get("evidence", []):
                e.update(seal(e.pop("quote")))
            out.append(q)
    out.sort(key=lambda q: q["id"])
    QUESTIONS.write_text(
        "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in out), encoding="utf-8"
    )
    print(f"{len(out)} questions written to {QUESTIONS}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
