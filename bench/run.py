"""Retrieval benchmark: one command, no model, no API key.

usage: uv run python bench/run.py [--split all|dev|test] [--out results.json] [--home DIR]
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

from sn_docs_mcp.index import db_path

from common import DEFAULT_HOME, LOCK, Pages, Tools, load_questions, setup
from textnorm import has_sealed, norm, words

TOP = 8
_PATH = re.compile(r"^\s+path: (markdown/\S+\.md)$", re.M)
WEAK = "Weak match"  # how search_docs marks results that miss some of the words


def _phrase(term: str) -> str:
    return '"' + " ".join(re.findall(r"[^\W_]+", term)) + '"'


def check_set(cfg, questions: list[dict], pages: Pages) -> list[str]:
    """Every answer must still be on its page, and every trap must still be absent."""
    problems = []
    for q in questions:
        for e in q.get("evidence", []):
            if not pages.proves(e["family"], e["path"], e):
                problems.append(f"{q['id']}: evidence is not on {e['path']} ({e['family']})")
        for term in q.get("absent", []):
            # The index finds candidates fast (it stems, so it only over-reports); words decide.
            con = sqlite3.connect(db_path(cfg, q["family"]))
            hits = con.execute("SELECT path FROM docs WHERE docs MATCH ?", (_phrase(term),)).fetchall()
            con.close()
            for (path,) in hits:
                if f" {norm(term)} " in f" {' '.join(pages.words(q['family'], path))} ":
                    problems.append(f"{q['id']}: trap term '{term}' is on {path} ({q['family']})")
    return problems


def rank_of(out: str, family: str, evidence: list[dict], pages: Pages) -> tuple[int, str]:
    """1-based rank of the first result whose page proves the answer, 0 when none does."""
    for i, path in enumerate(_PATH.findall(out), 1):
        if any(pages.proves(family, path, e) for e in evidence):
            return i, path
    return 0, ""


def score_search(q: dict, tools: Tools, pages: Pages) -> dict:
    row: dict = {}
    families = sorted({e["family"] for e in q.get("evidence", [])} or {q["family"]})
    for field in ("query", "question"):
        ranks, readable, weak = [], [], []
        for family in families:
            out = tools.call("search_docs", query=q[field], family=family, limit=TOP)
            weak.append(WEAK in out)
            evidence = [e for e in q.get("evidence", []) if e["family"] == family]
            if not evidence:
                continue
            rank, path = rank_of(out, family, evidence, pages)
            ranks.append(rank)
            text = words(tools.call("get_topic", path=path, family=family, query=q[field])) if rank else []
            readable.append(any(has_sealed(text, e) for e in evidence))
        row[field] = {"weak": any(weak)}
        if ranks:  # a comparison counts only when both releases' pages are found
            row[field]["rank"] = 0 if 0 in ranks else max(ranks)
            row[field]["readable"] = all(readable)
    return row


def score_changed(q: dict, tools: Tools) -> dict:
    found = False
    for product in filter(None, (q["product"], q.get("folder"))):
        out = tools.call(
            "what_changed", product=product, from_family=q["from"], to_family=q["to"], query=q["query"]
        )
        text = words(out)
        newer = [e for e in q["evidence"] if e["family"] == q["to"]]
        found = found or any(has_sealed(text, e) for e in newer)
    return {"what_changed": found}


_worker: dict = {}


def _start_worker(cfg) -> None:
    _worker.update(tools=Tools(cfg), pages=Pages(cfg))


def score(q: dict) -> dict:
    tools, pages = _worker["tools"], _worker["pages"]
    row = {"id": q["id"], "kind": q["kind"], "split": q["split"]}
    if q["kind"] != "changed":
        row.update(score_search(q, tools, pages))
    if q["kind"] in ("changed", "compare"):
        row.update(score_changed(q, tools))
    return row


def search_times(cfg, questions: list[dict]) -> dict[str, list[float]]:
    """Milliseconds per search, one at a time, on the first 30 lookups."""
    tools, out = Tools(cfg), {}
    sample = [q for q in questions if q["kind"] == "lookup"][:30]
    for field in ("query", "question"):
        out[field] = []
        for q in sample:
            t = time.perf_counter()
            tools.call("search_docs", query=q[field], family=q["family"], limit=TOP)
            out[field].append(1000 * (time.perf_counter() - t))
    return out


def pct(hits: int, n: int) -> str:
    return f"{hits}/{n} ({100 * hits / n:.0f}%)" if n else "0/0"


def summarize(rows: list[dict]) -> dict[str, str]:
    out: dict[str, str] = {}
    for kind, label in (("lookup", "Lookup"), ("compare", "Compare, both releases")):
        group = [r for r in rows if r["kind"] == kind]
        for field, name in (("query", "keywords"), ("question", "full question")):
            ranks = [r[field]["rank"] for r in group]
            for k in (1, 3, TOP):
                out[f"{label}, {name}: right page in top {k}"] = pct(sum(0 < x <= k for x in ranks), len(ranks))
            out[f"{label}, {name}: answer readable at default length"] = pct(
                sum(r[field]["readable"] for r in group), len(group))
    for kind, label in (("changed", "Release note questions"), ("compare", "Undocumented changes")):
        group = [r for r in rows if r["kind"] == kind]
        out[f"{label}: what_changed shows the change"] = pct(sum(r["what_changed"] for r in group), len(group))
    traps = [r for r in rows if r["kind"] == "trap"]
    found = [r for r in rows if r["kind"] == "lookup" and r["query"]["rank"]]
    out["Traps: search says the match is weak"] = pct(sum(r["query"]["weak"] for r in traps), len(traps))
    out["Lookups found: search wrongly says weak"] = pct(sum(r["query"]["weak"] for r in found), len(found))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--split", choices=("all", "dev", "test"), default="all")
    ap.add_argument("--home", type=Path, default=DEFAULT_HOME)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--check-only", action="store_true", help="only check the question set")
    args = ap.parse_args(argv)

    questions = load_questions(args.split)
    cfg = setup(args.home)
    problems = check_set(cfg, questions, Pages(cfg))
    if problems:
        print("\n".join(problems))
        return 1
    print(f"question set ok: {len(questions)} questions ({args.split})")
    if args.check_only:
        return 0

    with ProcessPoolExecutor(4, initializer=_start_worker, initargs=(cfg,)) as pool:
        rows = list(pool.map(score, questions))

    splits = {}
    for split in ("dev", "test") if args.split == "all" else (args.split,):
        group = [r for r in rows if r["split"] == split]
        splits[split] = summarize(group)
        print(f"\n{split}: {len(group)} questions")
        for name, value in splits[split].items():
            print(f"  {name:<62} {value}")
    times = search_times(cfg, questions)
    print()
    for field, name in (("query", "keywords"), ("question", "full question")):
        ms = times[field]
        print(f"search time, {name}: median {statistics.median(ms):.0f} ms, slowest {max(ms):.0f} ms")
    if args.out:
        result = {"date": date.today().isoformat(), "docs": LOCK["families"], "summary": splits, "search_ms": times, "rows": rows}
        args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
