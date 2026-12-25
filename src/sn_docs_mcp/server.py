"""MCP server (six read-only tools) and command line."""
from __future__ import annotations

import functools
import sqlite3
import sys
from collections.abc import Callable

try:
    from mcp.server.fastmcp import FastMCP
except ImportError:  # mcp 2.x renamed FastMCP to MCPServer
    from mcp.server.mcpserver import MCPServer as FastMCP

from .config import Config, load_config
from .delta import DeltaError, what_changed as delta_what_changed
from .gitdocs import DocsError, read_file, release_families, resolve_ref
from .index import IndexBuilding, IndexManager, _short_reason, build_index, db_path, query_terms
from .notes import NotesError, search_notes as notes_search
from .pagediff import Comparison, compare_pages
from .products import load_products, resolve_product
from .topic import parse_topic, passages, strip_html

INSTRUCTIONS = (
    "Answer ServiceNow product questions from these tools only. Lead with a short answer. "
    "When the question names releases, give one line per release. Keep documentation and "
    "the user's own notes apart: label note results 'From your notes (tested, not docs)'. "
    "Tie every claim to a numbered source with its link, listed under 'Sources'. "
    "If no topic covers part of the question, say so under 'Not in the docs' instead of guessing."
)

MAX_TOTAL_CHARS = 24000  # whole what_changed answer; each page is capped separately

KNOWN_ERRORS = (DocsError, DeltaError, NotesError, IndexBuilding, ValueError)

NO_PRODUCT_MAP = (
    "No product map loaded. Set SN_PRODUCTS to a products.tsv to use product keys; "
    "until then, pass a docs folder such as "
    "employee-service-management/workplace-reservation-management."
)

def _safe(fn: Callable[..., str]) -> Callable[..., str]:
    """Known errors return their message; anything else a fixed plain sentence."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs) -> str:
        try:
            return fn(*args, **kwargs)
        except KNOWN_ERRORS as e:
            message = e.message if isinstance(e, NotesError) else str(e)
            return message
        except Exception as e:
            print(f"sn-docs-mcp: {fn.__name__} failed: {e!r}", file=sys.stderr)
            return f"Something went wrong: {type(e).__name__}. Check the server log."

    return wrapper


def _comparison_text(c: Comparison, from_family: str, to_family: str, query: str | None) -> str:
    lines = [
        "", "",
        f"# Docs pages compared, {from_family} against {to_family} (not release notes)",
        f"folders: {', '.join(c.folders)}"
        + (f" ({c.more_folders} more fit the name; give a folder path to pick one)" if c.more_folders else ""),
        f"{c.changed} pages edited, {c.added} only in {to_family}, {c.removed} only in {from_family}. "
        "A docs edit is not always a product change.",
    ]
    for p in c.pages:
        lines += ["", f"## {p.title}  [{p.status}]"]
        if p.old_link:
            lines.append(f"{from_family} link: {p.old_link}")
        if p.new_link:
            lines.append(f"{to_family} link: {p.new_link}")
        lines += [f"{from_family} only: {ln}" for ln in p.was]
        lines += [f"{to_family} only: {ln}" for ln in p.now]
    if not c.pages:
        lines.append(
            "No compared page matches the query." if query else "Add a query to see the lines that differ."
        )
    return "\n".join(lines)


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
        rows = release_families(cfg.docs_dir)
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
        hits, note = manager.search(family, query, globs, topic_type, limit)
        head = (
            f'search_docs  family={family}  product={product or "-"}  '
            f'query={query}  ({len(hits)} hits)'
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
    def get_topic(
        path: str, family: str = "brazil", max_chars: int = 12000, query: str | None = None
    ) -> str:
        """Read one docs topic by its path (from search_docs) for a release family. Some topics are
        very long: pass a query to get the parts that match it when the topic does not fit."""
        if not path.startswith("markdown/") or not path.endswith(".md") or ".." in path.split("/"):
            raise ValueError("The path must start with markdown/ and end with .md, as search_docs shows it.")
        max_chars = max(1, int(max_chars))
        ref = resolve_ref(cfg.docs_dir, family)
        if ref is None:
            known = ", ".join(f.name for f in release_families(cfg.docs_dir))
            raise DocsError(f"Unknown release family '{family}'. Known: {known}.")
        text = read_file(cfg.docs_dir, ref, path)
        if text is None:
            return f"No topic at {path} on {family}. It may be new or renamed in that release."
        t = parse_topic(path, text, family)
        body = strip_html(t.body)
        first, _, rest = body.partition("\n")
        if first.strip() == f"# {t.title}":
            body = rest.lstrip("\n")
        cut = len(body) > max_chars
        found = passages(body, query_terms(query), max_chars) if cut and query else ""
        if found:
            return (
                f"# {t.title}\nlink: {t.link}\n\n{found}\n\n"
                f"[only the parts that match, from {len(body)} characters]"
            )
        out = f"# {t.title}\nlink: {t.link}\n\n{body[:max_chars].rstrip()}"
        if cut and query:
            out += f"\n\n[no part matches the query; cut at {max_chars} characters]"
        elif cut:
            out += f"\n\n[cut at {max_chars} characters; ask with a query or a larger max_chars for more]"
        return out

    @_safe
    def what_changed(product: str, from_family: str, to_family: str, query: str | None = None) -> str:
        """What changed for a product between two release families. product is a name as the docs
        write it, a key from list_products or a docs folder. Give a query to narrow it: you then get
        the matching release notes plus the docs pages whose text differs between the releases."""
        key = product.lower().strip()
        query = (query or "").strip() or None
        if from_family == to_family:
            raise ValueError("Give two different release families to compare.")
        products = _products()
        problem = None
        try:
            pages = delta_what_changed(cfg.docs_dir, products, key, from_family, to_family, query)
        except DeltaError as e:
            pages, problem = [], e
        known = {f.name for f in release_families(cfg.docs_dir)}
        compared = None
        if (query or not pages) and {from_family, to_family} <= known:
            compared = compare_pages(cfg.docs_dir, products, key, from_family, to_family, query)
        if not pages and (compared is None or (query and not compared.pages)):
            if problem is not None:
                raise problem
            return f'No {from_family} to {to_family} release notes match product "{product}".'
        out = f"what_changed  product={key}  {from_family} to {to_family}  ({len(pages)} pages)"
        if not pages:
            out += "\n\n" + (str(problem) if problem else "No release notes match this product.")
        # Compared pages are few and capped, so the release notes give way to them.
        tail = _comparison_text(compared, from_family, to_family, query) if compared else ""
        for shown, p in enumerate(pages):
            block = "\n".join(["", f"## {p.title}", f"link: {p.link}", "", p.text])
            if shown and len(out) + len(block) + len(tail) > MAX_TOTAL_CHARS:
                out += f"\n\n[{len(pages) - shown} more pages; narrow the product or add a query]"
                break
            out += "\n" + block
        return out + tail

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
            return f"No notes match: {query}"
        lines = [f"search_notes  query={query}  ({len(hits)} notes)", ""]
        for i, h in enumerate(hits, 1):
            pub = "yes" if h.public else "no"
            lines.append(f"{i}. {h.title}  [{h.type}, {h.product}, {h.release}, public: {pub}]")
            if h.snippet:
                lines.append(f"   {h.snippet}")
            lines.append(f"   path: {h.path}")
            if h.sources:
                lines.append("   sources:")
                lines += [f"     {s}" for s in h.sources[:3]]
                if len(h.sources) > 3:
                    lines.append(f"     ({len(h.sources) - 3} more sources in the note)")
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
                print(str(e), file=sys.stderr)
                return 1
            except Exception as e:
                print(f"Could not build the {family} index: {_short_reason(e)}.", file=sys.stderr)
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
