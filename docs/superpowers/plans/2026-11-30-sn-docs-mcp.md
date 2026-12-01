# sn-docs-mcp Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local, read-only MCP server that searches a clone of the public ServiceNow docs by release family, plus the owner's own notes, and returns every hit with a public link.

**Architecture:** Git objects are read directly (`git ls-tree`, `git cat-file --batch`) from `origin/<family>` refs, never checked out. One SQLite FTS5 index per family is cached on disk and keyed by commit; a stale or missing index is rebuilt in a background thread and swapped in atomically. A FastMCP stdio server exposes six tools that return compact plain text.

**Tech Stack:** Python 3.12+, `mcp` (FastMCP), `pyyaml`, stdlib `sqlite3` (FTS5), `pytest`, `uv`, hatchling.

**Spec:** Claude Doc "Docs MCP server design", https://claude.ai/artifact/HLUgZv5LGbpe11BcHFfF8k (approved by Arun 2026-11-30).

## Global Constraints

- Python `>=3.12`. Package `sn_docs_mcp` under `src/`, console script `sn-docs-mcp`.
- Env vars: `SN_DOCS` (default `~/Projects/ServiceNowDocs`), `SN_DOCS_CACHE` (default `~/.cache/sn-docs-mcp`), `SN_PRODUCTS` (optional path to products.tsv), `SN_NOTES` (optional path to a notes folder).
- Ref rule: use `origin/<family>` if it exists, else local `<family>`, else "unknown family".
- Never run `git fetch`, `checkout`, `switch` or any write against the docs clone.
- Link rule: front matter `canonical_url` if present, else `https://github.com/ServiceNow/ServiceNowDocs/blob/<family>/<path>`.
- Default family `brazil`. `search_docs` limit default 8, max 25. `get_topic` max_chars default 12000. `search_notes` limit default 5.
- No real docs text, real notes, products.tsv, instance names or customer data in the repo. Tests use fixtures built in temp folders.
- No em dashes (U+2014) anywhere in the repo. Commit messages: short, no attribution lines.
- Every tool error is one plain sentence (no tracebacks to the model).

## Review Focus

1. Query text with FTS5 syntax characters (`"`, `*`, `-`, `:`, parentheses, `AND`) must not raise; it is searched as plain words. Test in Task 4.
2. A family whose index does not exist yet must answer "building ... ask again in about 2 minutes" immediately, not block. Test in Task 4.
3. Topic files with malformed or missing front matter (no title, bad YAML) must still index, using the first `# ` heading or the file name as title. Test in Task 2.
4. `get_topic` on a path that does not exist on that family, or a path outside `markdown/`, returns a plain error. Test in Task 6.
5. Notes with broken front matter are skipped, not fatal; a `SN_NOTES` folder that does not exist gives a plain message. Test in Task 3.

---

## File Structure

| File | Responsibility |
|---|---|
| `pyproject.toml` | package, deps, console script, pytest config |
| `src/sn_docs_mcp/config.py` | `Config` from env |
| `src/sn_docs_mcp/gitdocs.py` | ref resolution, family listing, reading files from git objects |
| `src/sn_docs_mcp/topic.py` | front matter parsing, HTML stripping, link rule |
| `src/sn_docs_mcp/products.py` | products.tsv loading and path matching |
| `src/sn_docs_mcp/notes.py` | notes search from disk |
| `src/sn_docs_mcp/index.py` | FTS5 build, freshness, background rebuild, search |
| `src/sn_docs_mcp/delta.py` | what_changed over `delta-<from>-<to>` |
| `src/sn_docs_mcp/server.py` | FastMCP tools, text formatting, CLI `main()` |
| `tests/conftest.py` | fixture docs repo with an `origin`, fixture notes, fixture products.tsv |
| `README.md`, `LICENSE`, `BUILD.md`, `docs/show/` | docs and proof |

## Task 1: Scaffold, config and fixtures

**Files:** Create `pyproject.toml`, `LICENSE` (MIT, "Arunkumaar Saravanen", 2026), `.gitignore`, `src/sn_docs_mcp/__init__.py`, `src/sn_docs_mcp/config.py`, `tests/conftest.py`, `tests/test_config.py`.

**Interfaces:**
- Produces: `Config(docs_dir: Path, cache_dir: Path, products_path: Path | None, notes_dir: Path | None)` frozen dataclass; `load_config(env: Mapping[str, str] | None = None) -> Config` (expands `~`).
- Produces fixtures: `docs_repo` (Path to a clone whose `origin/brazil` and `origin/zurich` exist; local branch is `brazil`), `notes_dir`, `products_tsv`, `cfg` (a `Config` pointing at those with `cache_dir=tmp_path/"cache"`).
- Fixture content (made up, not real docs): on `brazil`: `markdown/employee-service-management/workplace-reservation-management/reserve-workplace-items.md` (task, has canonical_url, body mentions "On behalf of"), `.../wsd-reservation-mgmt-ovw.md` (concept), `markdown/employee-service-management/workplace-agent-for-mobile/use-workplace-agent-mobile.md` (concept, body mentions "on behalf" once, title does not), `markdown/now-platform/broken.md` (no front matter, `# Broken topic` heading), `markdown/delta-zurich-brazil/brazil-zurich-servicenowottoforworkplaceservicedeliverywsd-release-notes.md` (HTML table mentioning "reservation"), `markdown/delta-zurich-brazil/brazil-zurich-legalservicedelivery-release-notes.md`. On `zurich`: the same reserve topic without canonical_url and different wording. Notes: `wsd/reservable-module.md` (valid, `public: false`, release brazil), `wsd/broken.md` (invalid YAML). products.tsv: header plus `wsd` row (`employee-service-management/workplace-reservation-management employee-service-management/workplace-agent-for-mobile`, store `-`, delta `*workplace*`) and `lsd` row (`employee-service-management/legal-*.md`, `-`, `*legal*`).

- [ ] Step 1: Write `tests/test_config.py`: `test_defaults` (empty env gives `docs_dir == Path.home()/"Projects/ServiceNowDocs"`, products and notes `None`), `test_env_overrides` (all four vars set and expanded).
- [ ] Step 2: Run `uv run pytest tests/test_config.py -v`, expect FAIL (import error).
- [ ] Step 3: Implement `config.py` and the fixtures; deps `mcp>=1.2`, `pyyaml>=6`; dev dep `pytest>=8`.
- [ ] Step 4: Run `uv run pytest -v`, expect PASS. Add `tests/test_fixtures.py::test_origin_refs_exist` asserting `git -C docs_repo rev-parse --verify origin/zurich` succeeds.
- [ ] Step 5: Commit `scaffold: package, config, fixtures`.

## Task 2: Git reading and topic parsing

**Files:** Create `src/sn_docs_mcp/gitdocs.py`, `src/sn_docs_mcp/topic.py`, `tests/test_gitdocs.py`, `tests/test_topic.py`.

**Interfaces:**
- Consumes: `Config`, fixtures.
- Produces (gitdocs): `resolve_ref(docs: Path, family: str) -> str | None`; `Family(name: str, ref: str, commit: str, date: str)`; `list_families(docs: Path) -> list[Family]` (from `origin/*` minus `HEAD`, plus local branches with no origin twin, sorted by name); `commit_of(docs: Path, ref: str) -> str`; `iter_markdown(docs: Path, ref: str, prefix: str = "markdown/") -> Iterator[tuple[str, str]]` yielding `(path, text)` for `*.md` blobs via one `git cat-file --batch` process; `read_file(docs: Path, ref: str, path: str) -> str | None`; `list_dir(docs: Path, ref: str, path: str) -> list[str]` (names only). Raise `DocsError(message)` for a missing clone.
- Produces (topic): `Topic(path, title, description, topic_type, release, link, body)`; `parse_topic(path: str, text: str, family: str) -> Topic`; `strip_html(text: str) -> str`; `link_for(meta: dict, family: str, path: str) -> str`.

- [ ] Step 1: Tests. `test_resolve_ref_prefers_origin` (`"origin/brazil"`), `test_resolve_ref_unknown` (`None` for `"tokyo"`), `test_list_families` (names `["brazil", "zurich"]`, 40-char commits), `test_iter_markdown_reads_all` (fixture count of `.md` under markdown/ on brazil, text starts with `---` for the reserve topic), `test_read_file_missing` (`None`), `test_list_dir_delta` (both delta names), `test_missing_clone_raises` (`DocsError`). Topic: `test_parse_front_matter` (title, topic_type `task`, canonical link), `test_link_fallback_github` (zurich topic gives `https://github.com/ServiceNow/ServiceNowDocs/blob/zurich/markdown/...`), `test_no_front_matter_uses_heading` (`"Broken topic"`), `test_bad_yaml_falls_back` (title from heading, no exception), `test_strip_html` (`"<td>\n\nZurich\n\n</td>"` gives text containing `Zurich` and no `<`), `test_body_excludes_front_matter`.
- [ ] Step 2: Run, expect FAIL.
- [ ] Step 3: Implement. Front matter is the block between a leading `---` line and the next `---` line, parsed with `yaml.safe_load`; on any YAML error use `{}`. Title order: front matter `title`, first `# ` line, file stem. Unescape `\(` and `\)` in titles. `strip_html` removes tags with a regex and collapses runs of blank lines.
- [ ] Step 4: Run, expect PASS.
- [ ] Step 5: Commit `git reading and topic parsing`.

## Task 3: Products and notes (parallel with Task 2)

**Files:** Create `src/sn_docs_mcp/products.py`, `src/sn_docs_mcp/notes.py`, `tests/test_products.py`, `tests/test_notes.py`.

**Interfaces:**
- Produces (products): `Product(key: str, docs_globs: list[str], delta_glob: str | None)`; `load_products(path: Path | None) -> dict[str, Product]` (empty dict when `None`); `path_globs(product: Product) -> list[str]` returning SQLite GLOB patterns over full paths: `*.md` glob `g` gives `markdown/g`; a glob containing `*` gives `markdown/g` and `markdown/g/*`; a plain folder gives `markdown/g/*`; `resolve_product(name: str, products: dict) -> list[str]` (a known key gives its globs; otherwise the name is a folder prefix and gives `[f"markdown/{name}*"]`); `delta_matches(product: Product | None, name_filter: str, filename: str) -> bool` (fnmatch on the file name with the product's delta glob; with no product, case-insensitive substring of `name_filter`).
- Produces (notes): `NoteHit(title, product, type, release, public: bool, path: str, sources: list[str], snippet: str, score: int)`; `search_notes(notes_dir: Path | None, query: str, product: str | None = None, release: str | None = None, type: str | None = None, limit: int = 5) -> list[NoteHit]`; raises `NotesError(message)` when `notes_dir` is `None` ("Set SN_NOTES to your notes folder to search notes.") or does not exist.

- [ ] Step 1: Tests. Products: `test_load_products` (keys `{"wsd","lsd"}`, wsd delta glob `*workplace*`), `test_path_globs_folder_and_md` (wsd gives `markdown/employee-service-management/workplace-reservation-management/*`; lsd gives `markdown/employee-service-management/legal-*.md`), `test_resolve_unknown_is_prefix`, `test_delta_matches_product` and `test_delta_matches_name_filter`, `test_load_products_none` (`{}`). Notes: `test_search_notes_finds_by_title_word` (query `reservable` hits the valid note, `public is False`, sources list non-empty), `test_broken_note_skipped`, `test_filter_by_product_and_release`, `test_notes_unset_raises`, `test_notes_missing_dir_raises`.
- [ ] Step 2: Run, expect FAIL.
- [ ] Step 3: Implement. Notes: walk `*.md` under `notes_dir` (skip `INDEX.md`), parse front matter with `yaml.safe_load`, skip on error or no `title`. Score = 3 per query word in title + 1 per occurrence in body (case-insensitive); drop score 0; sort by score then title. Snippet: up to 200 chars around the first body match.
- [ ] Step 4: Run, expect PASS.
- [ ] Step 5: Commit `products map and notes search`.

## Task 4: Index build, freshness and search

**Files:** Create `src/sn_docs_mcp/index.py`, `tests/test_index.py`.

**Interfaces:**
- Consumes: `resolve_ref`, `commit_of`, `iter_markdown` (Task 2); `parse_topic` (Task 2).
- Produces: `Hit(title, topic_type, snippet, path, link)`; `build_index(cfg: Config, family: str) -> Path` (synchronous; writes `<cache>/<family>.db.tmp` then `os.replace` to `<family>.db`); `class IndexManager(cfg)` with `status(family) -> Literal["ready","stale","building","missing"]`, `ensure(family) -> str` (starts a background rebuild for missing or stale, never blocks, returns the status after starting), `search(family, query, globs: list[str] | None = None, topic_type: str | None = None, limit: int = 8) -> tuple[list[Hit], str]` where the second value is a note: `""`, `"Results may be one docs fetch behind; the index is rebuilding."`, or raises `IndexBuilding(family)` when no db exists yet. `IndexBuilding` message: `"Building the <family> index for the first time, ask again in about 2 minutes."`
- Schema: `meta(key TEXT PRIMARY KEY, value TEXT)` with `commit`, `built_at`; `docs` FTS5 `(path UNINDEXED, title, description, body, topic_type UNINDEXED, link UNINDEXED)`, tokenizer `porter unicode61`. Rank `bm25(docs, 0, 10, 4, 1)`, multiplied by `1.15` for `concept` and `reference` (bm25 is negative: larger magnitude is better). Snippet `snippet(docs, 3, '', '', '...', 20)`.
- Query handling: split on non-word characters, drop empties, quote each token (`"tok"`), join with spaces (AND). If that returns nothing, retry joined with ` OR `. Empty query raises `ValueError("Give a few words to search for.")`.

- [ ] Step 1: Tests. `test_build_and_search_ranks_title_first` (query `on behalf reservation`, wsd globs: first hit is `Reserve workplace items`, not the mobile topic), `test_topic_type_filter`, `test_globs_filter_excludes_other_products`, `test_special_characters_query_does_not_raise` (query `'"reserve" AND (desk) -on: *'`), `test_missing_index_raises_building_and_starts_thread` (manager on a fresh cache: `IndexBuilding` raised in under 1 s; after joining the thread `status == "ready"`), `test_stale_after_new_commit` (commit a new topic to the fixture origin branch, `status == "stale"`, search still returns with the "one docs fetch behind" note), `test_atomic_replace_no_tmp_left`.
- [ ] Step 2: Run, expect FAIL.
- [ ] Step 3: Implement. One lock and one thread per family; `status` compares stored commit to `commit_of(resolve_ref(...))`. Open SQLite read connections per call (`check_same_thread=False` not needed).
- [ ] Step 4: Run, expect PASS.
- [ ] Step 5: Commit `fts5 index with background rebuild`.

## Task 5: What changed (parallel with Task 4)

**Files:** Create `src/sn_docs_mcp/delta.py`, `tests/test_delta.py`.

**Interfaces:**
- Consumes: `resolve_ref`, `list_dir`, `read_file` (Task 2); `parse_topic`, `strip_html` (Task 2); `Product`, `delta_matches` (Task 3).
- Produces: `DeltaPage(title, path, link, text)`; `what_changed(docs: Path, products: dict, product: str, from_family: str, to_family: str, query: str | None = None, max_chars: int = 8000) -> list[DeltaPage]`; raises `DeltaError(message)`. Folder `markdown/delta-<from>-<to>/` read on the `to_family` ref. Missing folder message: `"No release notes for <from> to <to>. Available pairs into <to>: <comma list>."` With `query`, keep only paragraphs (blank-line separated, after `strip_html`) containing any query word, plus the page's first paragraph; trim each page to `max_chars`.

- [ ] Step 1: Tests. `test_wsd_zurich_to_brazil` (one page, the WSD one, link is its canonical_url), `test_query_filters_paragraphs` (query `reservation` keeps the reservation line), `test_missing_pair_lists_available` (`yokohama`→`brazil` error contains `zurich`), `test_unknown_family`, `test_name_filter_without_products` (empty products dict, product `legal`, gives the legal page only).
- [ ] Step 2: Run, expect FAIL.
- [ ] Step 3: Implement.
- [ ] Step 4: Run, expect PASS.
- [ ] Step 5: Commit `what_changed over delta folders`.

## Task 6: MCP server and CLI

**Files:** Create `src/sn_docs_mcp/server.py`, `tests/test_server.py`.

**Interfaces:**
- Consumes: everything above.
- Produces: `build_server(cfg: Config) -> FastMCP` registering `list_families`, `search_docs(query, family="brazil", product=None, topic_type=None, limit=8)`, `get_topic(path, family="brazil", max_chars=12000)`, `what_changed(product, from_family, to_family, query=None)`, `search_notes(query, product=None, release=None, type=None, limit=5)`, `list_products()`; each returns `str`. `main(argv: list[str] | None = None) -> int`: no args runs stdio; `index <family>...` builds synchronously and prints `"<family>: <n> topics, commit <short>"`.
- Server `instructions` text (exact, shapes Claude's answers): "Answer ServiceNow product questions from these tools only. Lead with a short answer. When the question names releases, give one line per release. Keep documentation and the user's own notes apart: label note results 'From your notes (tested, not docs)'. Tie every claim to a numbered source with its link, listed under 'Sources'. If no topic covers part of the question, say so under 'Not in the docs' instead of guessing."
- Text format for `search_docs` header: `search_docs  family=<f>  product=<p or ->  query="<q>"  (<n> hits)` then numbered blocks as in the spec, then the freshness note if any. `get_topic` output: `# <title>`, `link: <link>`, blank line, body; when cut, end with `[cut at <max_chars> characters; ask with a larger max_chars for more]`. Paths not starting with `markdown/` or ending `.md` are an error. `limit` clamped to 1..25.

- [ ] Step 1: Tests (call the tool functions through `build_server` with the fixture `cfg`, after `build_index` for brazil and zurich): `test_search_docs_text` (contains `1. Reserve workplace items  [task]` and its link), `test_search_docs_unknown_family` (plain sentence, no traceback), `test_get_topic_cut` (max_chars 50 gives the cut line), `test_get_topic_bad_path`, `test_get_topic_missing_on_family`, `test_what_changed_text`, `test_search_notes_label_free_text` (contains the note title and `public: no`), `test_list_products_without_file`, `test_cli_index` (`main(["index","brazil"]) == 0`), `test_no_em_dash_in_repo` (scan all tracked text files for U+2014).
- [ ] Step 2: Run, expect FAIL.
- [ ] Step 3: Implement. One `IndexManager` per server. Wrap every tool body so known errors (`DocsError`, `DeltaError`, `NotesError`, `IndexBuilding`, `ValueError`) return their message, and anything else returns `"Something went wrong: <type name>. Check the server log."`.
- [ ] Step 4: Run full suite `uv run pytest -q`, expect all PASS.
- [ ] Step 5: Commit `mcp server and cli`.

## Task 7: Docs, install and real-clone check (Claude, on the Mac)

**Files:** Create `README.md` (what it is, install with uv, `claude mcp add`, Claude Desktop config snippet, env vars, the six tools, "reads your own clone, ships no docs"), `BUILD.md` per the /build template, `docs/show/` (screenshots added after the run).

- [ ] Step 1: Push to `arunsaravanen/sn-docs-mcp`, clone to `~/Projects/sn-docs-mcp` on the Mac, `uv sync`, `uv run pytest -q` passes there.
- [ ] Step 2: `uv run sn-docs-mcp index brazil zurich australia yokohama` with `SN_DOCS` default; record topic counts and build times.
- [ ] Step 3: Register: `claude mcp add sn-docs --scope user -e SN_PRODUCTS=... -e SN_NOTES=... -- uv --directory ~/Projects/sn-docs-mcp run sn-docs-mcp`, and add the same server to Claude Desktop's config (back up the file first).
- [ ] Step 4: Real check through a headless MCP client script: the WSD scenario (`search_docs` brazil wsd "reserve on behalf", `what_changed` wsd zurich brazil "reservation", `search_notes` "reservable") returns hits with links; the reserve topic ranks above the mobile topic.
- [ ] Step 5: Commit `readme, build notes`; Build Board row (Claude and AI, Built, repo link).
