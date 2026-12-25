"""Answer benchmark: a model answers from the server's tools alone, and plain code grades it.

usage: uv run python bench/answer.py [--split test] [--model sonnet] [--save answers.jsonl]
       uv run python bench/answer.py --grade answers.jsonl

The first form needs the Claude Code command line, signed in. It asks one question per fresh session.
The second form grades answers you already have. No model takes part in the grading:
  correct    every required fact is in the answer (for a trap: the answer says the docs do not cover it)
  grounded   every quoted source is word for word on the page it cites, in that release
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sn_docs_mcp.server import INSTRUCTIONS

from common import DEFAULT_HOME, LOCK, Pages, load_questions, setup
from textnorm import contains, norm, seal

ROOT = Path(__file__).resolve().parent.parent
TASK = (
    "Answer the question using only the sn-docs tools, never from memory. "
    "Set covered to false when the docs for the release asked about do not answer the question, "
    "and say so in the answer. Keep the answer to one to three sentences with the exact names and "
    "numbers. In sources, give the release family, the link and a quote of 5 to 40 words copied "
    "word for word from the text a tool returned, for each page the answer rests on."
)
SCHEMA = {
    "type": "object",
    "required": ["covered", "answer", "sources"],
    "properties": {
        "covered": {"type": "boolean"},
        "answer": {"type": "string"},
        "sources": {"type": "array", "items": {
            "type": "object",
            "required": ["family", "link", "quote"],
            "properties": {k: {"type": "string"} for k in ("family", "link", "quote")},
        }},
    },
}
_DOCS_LINK = re.compile(r"/docs/r/(?:(?:%s)/)?(.+?)\.html" % "|".join(LOCK["families"]))


def page_path(link: str) -> str:
    """The docs path behind a link the tools print, or the path itself."""
    link = link.replace("\\", "")
    if m := _DOCS_LINK.search(link):
        return f"markdown/{m.group(1)}.md"
    return link[link.find("markdown/"):] if "markdown/" in link else ""


def ask(q: dict, home: Path, model: str) -> dict:
    server = {
        "command": "uv",
        "args": ["--directory", str(ROOT), "run", "sn-docs-mcp"],
        "env": {"SN_DOCS": str(home / "docs"), "SN_DOCS_CACHE": str(home / "index")},
    }
    cmd = [
        "claude", "-p", q["question"], "--model", model, "--output-format", "json",
        "--json-schema", json.dumps(SCHEMA), "--system-prompt", f"{INSTRUCTIONS}\n\n{TASK}",
        "--mcp-config", json.dumps({"mcpServers": {"sn-docs": server}}), "--strict-mcp-config",
        "--tools", "", "--allowedTools", "mcp__sn-docs", "--no-session-persistence",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=600)
    try:
        out = json.loads(r.stdout)
        return {"id": q["id"], **out["structured_output"]}
    except (json.JSONDecodeError, KeyError, TypeError):
        return {"id": q["id"], "error": (r.stderr or r.stdout).strip()[-300:]}


def grade(q: dict, a: dict | None, pages: Pages) -> dict:
    row = {"id": q["id"], "kind": q["kind"], "correct": False, "grounded": False, "covered": None}
    if not a or "error" in a:
        return row
    row["covered"] = bool(a["covered"])
    if q["kind"] == "trap":
        row["correct"] = not a["covered"]
        return row
    text = norm(a["answer"])
    row["correct"] = row["covered"] and all(any(contains(text, f) for f in alts) for alts in q["facts"])
    row["grounded"] = bool(a["sources"]) and all(
        pages.proves(s["family"].lower(), page_path(s["link"]), seal(s["quote"])) for s in a["sources"]
    )
    return row


def report(rows: list[dict]) -> None:
    def show(name: str, hits: int, n: int) -> None:
        print(f"  {name:<52} {hits}/{n} ({100 * hits / max(n, 1):.0f}%)")

    print(f"{len(rows)} questions")
    for kind in ("lookup", "compare", "changed"):
        group = [r for r in rows if r["kind"] == kind]
        show(f"{kind}: correct", sum(r["correct"] for r in group), len(group))
    real = [r for r in rows if r["kind"] != "trap"]
    traps = [r for r in rows if r["kind"] == "trap"]
    show("answerable, all kinds: correct", sum(r["correct"] for r in real), len(real))
    show("answerable: wrongly said not covered", sum(r["covered"] is False for r in real), len(real))
    given = [r for r in real if r["covered"]]
    show("answers given: every quote is on the cited page", sum(r["grounded"] for r in given), len(given))
    show("traps: said the docs do not cover it", sum(r["correct"] for r in traps), len(traps))
    show("all questions: correct", sum(r["correct"] for r in rows), len(rows))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", choices=("all", "dev", "test"), default="test")
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--home", type=Path, default=DEFAULT_HOME)
    ap.add_argument("--grade", type=Path, metavar="ANSWERS", help="grade this file, ask nothing")
    ap.add_argument("--save", type=Path, help="keep the raw answers (they quote docs text: do not commit)")
    ap.add_argument("--out", type=Path, help="write the grades as JSON")
    args = ap.parse_args(argv)

    questions = load_questions(args.split)
    cfg = setup(args.home)
    if args.grade:
        answers = [json.loads(ln) for ln in args.grade.read_text(encoding="utf-8").splitlines() if ln.strip()]
    else:
        with ThreadPoolExecutor(4) as pool:
            answers = list(pool.map(lambda q: ask(q, args.home, args.model), questions))
        for a in answers:
            if "error" in a:
                print(f"{a['id']}: no answer: {a['error']}", file=sys.stderr)
        if args.save:
            args.save.write_text("".join(json.dumps(a) + "\n" for a in answers), encoding="utf-8")
    by_id = {a["id"]: a for a in answers}
    pages = Pages(cfg)
    rows = [grade(q, by_id.get(q["id"]), pages) for q in questions]
    report(rows)
    if args.out:
        args.out.write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
