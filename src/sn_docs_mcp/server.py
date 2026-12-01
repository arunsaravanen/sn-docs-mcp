"""MCP server (six read-only tools) and command line."""
from __future__ import annotations

import functools
import re
import sqlite3
import sys
from collections.abc import Callable

try:
    from mcp.server.fastmcp import FastMCP
except ImportError:  # mcp 2.x renamed FastMCP to MCPServer
    from mcp.server.mcpserver import MCPServer as FastMCP

from .config import Config, load_config
from .delta import DeltaError, what_changed as delta_what_changed
from .gitdocs import DocsError, list_families as list_families_git, read_file, resolve_ref
from .index import IndexBuilding, IndexManager, build_index, db_path
from .notes import NotesError, search_notes as notes_search
from .products import load_products, resolve_product
from .topic import parse_topic, strip_html

INSTRUCTIONS = (
    "Answer ServiceNow product questions from these tools only. Lead with a short answer. "
    "When the question names releases, give one line per release. Keep documentation and "
    "the user's own notes apart: label note results 'From your notes (tested, not docs)'. "
    "Tie every claim to a numbered source with its link, listed under 'Sources'. "
    "If no topic covers part of the question, say so under 'Not in the docs' instead of guessing."
)

EXCLUDED_FAMILIES = {"main", "nofamily", "other", "store"}

KNOWN_ERRORS = (DocsError, DeltaError, NotesError, IndexBuilding, ValueError)

NO_PRODUCT_MAP = (
    "No product map loaded. Set SN_PRODUCTS to a products.tsv to use product keys; "
    "until then, pass a docs folder such as "
    "employee-service-management/workplace-reservation-management."
)

_KNOWN = re.compile(r"Known: ([^.]*)\.")


def _hide_excluded(message: str) -> str:
    def fix(m: re.Match) -> str:
        names = [n.strip() for n in m.group(1).split(",")]
        return "Known: " + ", ".join(n for n in names if n not in EXCLUDED_FAMILIES) + "."

    return _KNOWN.sub(fix, message)


def _safe(fn: Callable[..., str]) -> Callable[..., str]:
    """Known errors return their message; anything else a fixed plain sentence."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs) -> str:
        try:
            return fn(*args, **kwargs)
        except KNOWN_ERRORS as e:
            message = e.message if isinstance(e, NotesError) else str(e)
            return _hide_excluded(message)
        except Exception as e:
            print(f"sn-docs-mcp: {fn.__name__} failed: {e!r}", file=sys.stderr)
            return f"Something went wrong: {type(e).__name__}. Check the server log."

    return wrapper


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def build_server(cfg: Config) -> FastMCP:
    manager = IndexManager(cfg)
    server = FastMCP("sn-docs", instructions=INSTRUCTIONS)

    def _products():
        return load_products(cfg.products_path)

    @_safe
    def list_families() -> str:
        """List the release families available in the docs clone, with commit and date."""
        rows = [f for f in list_families_git(cfg.docs_dir) if f.name not in EXCLUDED_FAMILIES]
        if not rows:
            return "No release families found in the docs clone."
        lines = [f"list_families  ({len(rows)} families)"]
        lines += [f"{f.name}  commit {f.commit[:7]}  {f.date[:10]}" for f in rows]
        return "\n".join(lines)

    @_safe
    def search_docs(
        query: str,
        family: str = "brazil",
        product: str | None = None,
        topic_type: str | None = None,
        limit: int = 8,
    ) -> str:
        """Search the ServiceNow docs for one release family. product is a key from
        list_products or a docs folder name; topic_type filters by concept, task or reference."""
        limit = _clamp(limit, 1, 25)
        globs = resolve_product(product.lower(), _products()) if product else None
        manager.ensure(family)
        hits, note = manager.search(family, query, globs, topic_type, limit)
        head = (
            f'search_docs  family={family}  product={product or "-"}  '
            f'query="{query}"  ({len(hits)} hits)'
        )
        if not hits:
            return head + ("\n" + note if note else "")
        lines = [head, ""]
        for i, h in enumerate(hits, 1):
            lines.append(f"{i}. {h.title}  [{h.topic_type or '-'}]")
            if h.snippet:
                lines.append(f"   {' '.join(h.snippet.split())}")
            lines.append(f"   path: {h.path}")
            lines.append(f"   link: {h.link}")
            lines.append("")
        if note:
            lines.append(note)
        return "\n".join(lines).rstrip()

    @_safe
    def get_topic(path: str, family: str = "brazil", max_chars: int = 12000) -> str:
        """Read one docs topic by its path (from search_docs) for a release family."""
        if not path.startswith("markdown/") or not path.endswith(".md") or ".." in path.split("/"):
            raise ValueError("The path must start with markdown/ and end with .md, as search_docs shows it.")
        max_chars = max(1, int(max_chars))
        ref = resolve_ref(cfg.docs_dir, family)
        if ref is None:
            known = ", ".join(
                f.name for f in list_families_git(cfg.docs_dir) if f.name not in EXCLUDED_FAMILIES
            )
            raise DocsError(f"Unknown release family '{family}'. Known: {known}.")
        text = read_file(cfg.docs_dir, ref, path)
        if text is None:
            return f"No topic at {path} on {family}. It may be new or renamed in that release."
        t = parse_topic(path, text, family)
        body = strip_html(t.body)
        cut = len(body) > max_chars
        out = f"# {t.title}\nlink: {t.link}\n\n{body[:max_chars].rstrip()}"
        if cut:
            out += f"\n\n[cut at {max_chars} characters; ask with a larger max_chars for more]"
        return out

    @_safe
    def what_changed(product: str, from_family: str, to_family: str, query: str | None = None) -> str:
        """Summarize the docs release notes between two families for a product."""
        key = product.lower()
        pages = delta_what_changed(cfg.docs_dir, _products(), key, from_family, to_family, query)
        if not pages:
            return f'No {from_family} to {to_family} release notes match product "{product}".'
        lines = [f"what_changed  product={key}  {from_family} to {to_family}  ({len(pages)} pages)"]
        for p in pages:
            lines += ["", f"## {p.title}", f"link: {p.link}", "", p.text]
        return "\n".join(lines)

    @_safe
    def search_notes(
        query: str,
        product: str | None = None,
        release: str | None = None,
        type: str | None = None,
        limit: int = 5,
    ) -> str:
        """Search the user's own notes (tested findings, not docs)."""
        hits = notes_search(cfg.notes_dir, query, product, release, type, _clamp(limit, 1, 25))
        if not hits:
            return f'No notes match "{query}".'
        lines = [f'search_notes  query="{query}"  ({len(hits)} notes)', ""]
        for i, h in enumerate(hits, 1):
            pub = "yes" if h.public else "no"
            lines.append(f"{i}. {h.title}  [{h.type}, {h.product}, {h.release}, public: {pub}]")
            if h.snippet:
                lines.append(f"   {h.snippet}")
            lines.append(f"   path: {h.path}")
            if h.sources:
                lines.append("   sources:")
                lines += [f"     {s}" for s in h.sources]
            lines.append("")
        return "\n".join(lines).rstrip()

    @_safe
    def list_products() -> str:
        """List product keys and the docs folders each one covers."""
        products = _products()
        if not products:
            return NO_PRODUCT_MAP
        return "\n".join(f"{k}: {' '.join(p.docs_globs)}" for k, p in products.items())

    for fn in (list_families, search_docs, get_topic, what_changed, search_notes, list_products):
        server.tool()(fn)
    return server


def _topic_count(cfg: Config, family: str) -> int:
    con = sqlite3.connect(db_path(cfg, family))
    try:
        return con.execute("SELECT count(*) FROM docs").fetchone()[0]
    finally:
        con.close()


def _commit(cfg: Config, family: str) -> str:
    con = sqlite3.connect(db_path(cfg, family))
    try:
        return con.execute("SELECT value FROM meta WHERE key = 'commit'").fetchone()[0][:7]
    finally:
        con.close()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "index":
        families = args[1:]
        if not families:
            print("usage: sn-docs-mcp index <family>...")
            return 2
        cfg = load_config()
        for family in families:
            try:
                build_index(cfg, family)
            except DocsError as e:
                print(_hide_excluded(str(e)), file=sys.stderr)
                return 1
            print(f"{family}: {_topic_count(cfg, family)} topics, commit {_commit(cfg, family)}")
        return 0
    if args:
        print("usage: sn-docs-mcp [index <family>...]")
        return 2
    build_server(load_config()).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
