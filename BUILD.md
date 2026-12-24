# ServiceNow docs MCP server
Lane: Claude and AI · Built: 2026-12-01 · Time spent: about 4 hours of review time, code written by Claude
What: A local MCP server that lets Claude answer ServiceNow product questions from the public docs, per release family, with a link for every claim.
Why: Helps anyone who answers customer questions about ServiceNow products give a sourced answer in seconds, and say what changed between releases.
How:
- Reads a local clone of the public ServiceNowDocs repo straight from git objects, never checking it out or fetching.
- Builds one SQLite full-text index per release family, keyed by commit, rebuilt in the background when the docs move.
- Six tools (search, read a topic, what changed between releases, list families and products, search your own notes) that return compact text with links.
Proof: 4 release families indexed (43,128 to 52,022 topics each, about 25 s per build), searches answer in under 0.2 s, 137 tests pass. On 2026-12-23 a model limited to 4 tool calls per question got 94 of 100 held-back questions right, up from 86 (bench/RESULTS.md). Screenshots: docs/show/ (to add).
Links: repo https://github.com/arunsaravanen/sn-docs-mcp · live none
Learned: (Arun to write, 2 to 3 lines in his own words)
Clickable: yes
