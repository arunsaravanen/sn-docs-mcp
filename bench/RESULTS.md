# How accurate is it?

Run on 2026-12-23. 166 questions, 4 release families (Yokohama, Zurich, Australia, Brazil), docs pinned to the commits in [docs.lock.json](docs.lock.json).

**A model limited to 4 tool calls per question got 94 of 100 right with the current version, up from 86 with the version before this benchmark.** Those 100 questions were held back while the fixes were being tuned. With up to 8 calls the scores are 99 and 98, so the main gain is fewer calls to reach an answer.

## Answers

Claude Sonnet answered using only this server's tools. An answer counts as correct only if it has every required fact.

| 100 held-back questions | Before, 4 calls | After, 4 calls | Before, 8 calls | Near-final version, 8 calls |
|---|---|---|---|---|
| Single fact in one release (43) | 36 | 41 | 43 | 43 |
| Same page compared across two releases (13) | 9 | 11 | 13 | 13 |
| What the release notes say changed (22) | 19 | 20 | 20 | 21 |
| Trap: the docs do not answer it, and the model said so (22) | 22 | 22 | 22 | 22 |
| **All (100)** | **86** | **94** | **98** | **99** |
| Said "not in the docs" when it was (of 78) | 13 | 4 | 1 | 1 |
| Answers where every quote is on the cited page | 64 of 65 | 74 of 74 | 77 of 77 | 76 of 77 |

At 4 calls, 11 questions went from wrong to right and 3 went from right to wrong. The current version used 2.8 calls per question, down from 3.2.

"Near-final" is the version before the code review fixes. It scored 96 at 4 calls, so expect scores to move a couple of points between runs.

## Search and "what changed", without a model

| 100 held-back questions | Before | After |
|---|---|---|
| Right page in the top 8, keyword search | 28 of 43 (65%) | 38 of 43 (88%) |
| Right page first, keyword search | 21 of 43 (49%) | 25 of 43 (58%) |
| Right page in the top 8, full question typed in | 16 of 43 (37%) | 39 of 43 (91%) |
| Both releases' pages found, keyword search | 9 of 13 (69%) | 13 of 13 (100%) |
| `what_changed` shows the release note | 0 of 22 (0%) | 21 of 22 (95%) |
| `what_changed` shows a change the release notes leave out | 0 of 13 (0%) | 10 of 13 (77%) |
| Trap questions that get a weak match warning | no warning existed | 16 of 22 (73%) |
| Good results that get the warning by mistake | no warning existed | 4 of 38 (11%) |
| Median search time, keywords (30 lookups from the whole set) | 84 ms | 130 ms |
| Median search time, full question (same 30) | 1,364 ms | 179 ms |

The "before" `what_changed` figures come from a server with no products.tsv. With a product map it would have found some of those pages.

## What was wrong, and what changed

- `what_changed` missed products typed with spaces: "MID Server" did not match the file name `midserver`. It now matches names the way the docs spell them, including products renamed from Now Assist to ServiceNow Otto.
- Release notes leave changes out. Workplace Service Delivery, for example, has notes for its AI features only. `what_changed` now also compares the product's docs pages between the two releases and shows the lines that differ, labelled as not release notes.
- Typing a full question found the wrong pages. Search wanted every word on one page, so it returned a few enormous ones. It now ignores question words, and for short queries it favours pages with more of the words.
- Search gave no sign of a poor match. It now says when no result has all the words, and names the missing ones.
- About 1 link in 10 had stray backslashes (10% of Brazil topics, 11% of Zurich). Those links are clean now.
- Very long pages were cut off before the answer. `get_topic` now takes a query and returns the parts that match.

## Where it still fails

- Keyword search leaves the right page out of the top 8 for `ai-l06`, `crm-l10`, `plat-l01`, `plat-l03` and `plat-l06`.
- `what_changed` does not show the change for `crm-d05` (release note), or for `ai-c02`, `ops-c03` and `plat-c02` (page comparison).
- With 4 calls, the model wrongly said `esm-l08`, `plat-c01`, `plat-c04` and `plat-d05` were not in the docs. `plat-d05` failed in four of the five runs.
- Also with 4 calls, `ops-l02` gave the limit but not the property name. `esm-d02` reads as right to a person but missed the accepted wording, so it is counted as wrong.
- The first keyword result is the right page only 58% of the time, so a model has to read past it.

## Method

### Questions

Six Claude agents wrote 170 questions across IT, employee, customer, security, risk, platform and AI products. They read the docs directly and were not allowed to use this server's search. Three other agents then checked every question against the docs, dropped 4 and corrected 49. No person has reviewed the set.

The 166 that remain are 72 single facts, 22 comparisons between releases, 36 release note questions and 36 traps. The traps ask about invented features, features from a later release, and things product docs never cover, such as prices.

### Practice and test sets

A hash of each question's id put 66 questions in a practice set and 100 in a test set. Fixes were tuned on the practice set only, and the tables above show the test set.

After the first test run, a code review found that search was dropping words such as "change" and "release", so "change management" searched for "management". No benchmark question had caught it. That and seven smaller bugs were fixed, and the "after" figures were measured again.

### Grading

Each answer is tied to a sentence on a docs page, stored as a hash because the docs text belongs to ServiceNow. The runner first confirms that every sentence is still there and every trap is still absent. Plain code does the grading, with no model involved.

### Limits

- Each figure comes from one run on small groups, so a few points either way mean little.
- The 4 call limit was added after the 8 call round showed almost no difference between the versions.
- Claude agents answered in batches of ten through a script that calls the same tools. In the 4 call runs, that script logged every call, and every quote but one was found in the logged output.
- `answer.py` below asks one question per fresh session with no call limit. Its Claude Code path has not been run end to end yet, so expect its numbers to differ somewhat.

## Run it yourself

```bash
uv run python bench/run.py      # search and what_changed: no model, no key
uv run python bench/answer.py   # answers: needs the Claude Code command line, signed in
```

The first run downloads the pinned docs and builds four indexes in `~/.cache/sn-docs-mcp-bench` (about 1.6 GB). It does not touch your own docs clone. Scores per question are in [results/](results/).
