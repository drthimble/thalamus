# Source: Hindsight

Read-only adapter for a bank-scoped Hindsight MCP endpoint: each source names its connection with
`hindsight = "<connection>"` and picks its `bank`; the endpoint `<url>/mcp/<bank>/` derives from the
`[hindsight.*]` connection's `url`.

| Facade tool | Upstream | Notes |
|---|---|---|
| `<name>_explore` | reflect → recall | reflect-first: orienting reflect (budget low), then recalls of the suggested queries (budget mid, `prefer_observations`: world facts an observation already restates are left out); falls back to a direct recall. The budgets and `prefer_observations` are config defaults (`explore.reflect_budget`, `explore.followup_budget`, `explore.prefer_observations`); the latest individual facts come from `<name>_recall` |
| `<name>_recall` | recall | no LLM, fast; `meta.date` is `occurred_start`, else `mentioned_at`; observations also get `meta.updated` = `mentioned_at` (their last revision; their `occurred_*` is the period they cover); `meta.until` is `occurred_end`, `meta.mentioned` is `mentioned_at` where `date` shows the event date (not for observations, left out on the same day), `meta.context` is Hindsight's `context` (from 1.3.2 on looked up in the answer's `contexts` by the memory's `context_ref`). Every recall sends `prefer_observations` (false here and in `memory_search_all`, the config value in explore): from Hindsight 1.1.0 on, an omitted value takes the bank's `recall_prefer_observations`. `sources=true` (Hindsight >= 1.1.0) adds `include_source_facts` with `sources_max_tokens` (default 4096): observations get `meta.sources` (the ids of their source facts), the returned facts follow the results with `meta.source_of` (the observations citing them; a fact that is also a result is shown once); a cut list adds a `truncated` warning |
| `<name>_reflect` | reflect | LLM synthesis, budget capped at low/mid; `sources=true` adds `include_based_on`: the memories the answer is based on follow it as items (Hindsight's order, no duplicates), mental models as `synthesized` (their ref is no page id), directives left out |
| `<name>_pages_tree` | get_page_tree | pages of the knowledge base, flat with meta.path (folders), question, tags, updated (last refresh), stale; empty = none created |
| `<name>_pages_search` | search_pages | ranked pages with snippet (synthesized), question, updated; limit 1-50, no tags filter (not in the MCP tool) |
| `<name>_pages_read` | get_page | one page as markdown with frontmatter (synthesized), updated |

Supports Hindsight 1.3.0 to 1.4.1. All tools ran against 1.2.1, 1.3.0 and 1.4.1 on 2026-12-30; before 1.2.1 the page tools had other names. The range moves with new releases: the newest is added, old ones drop out. `contract.lock.json` pins the newest, its `server_version`; another version adds `upstream_drift` only where it changes the definition of an upstream tool the facade uses, not where only the shape of a result changes (as `context_ref` in 1.3.2): read the release notes too. Without HINDSIGHT_API_MCP_ENABLED_TOOLS Hindsight offers every tool; with an allowlist the three page tools must be on it, otherwise every result of the source carries upstream_drift and thal smoke fails (upstream tools missing).

A recall always returns its nearest memories, also on a topic the bank knows nothing about. Where the best reranker
score stays below `weak_below` (default 0.1, 0 = never), `<name>_recall` and `<name>_explore` add the notice
`weak_matches`; no memory is left out. Without a reranker in Hindsight there is no score and no notice. The scale depends
on the reranker: the default is measured with bge-reranker-v2-m3 (90 recalls: 44 of 45 off-topic questions
below 0.1). `memory_search_all` reranks and shows a `score` of its own.

Upstream calls use a plain `fastmcp.Client` with the facade's own token; no client header is
forwarded. Hindsight reports errors as `{"error": ...}` results; the adapter raises `SourceError`.

## Upgrading Hindsight deliberately

1. `thal upstream diff <name>` shows what changed against `contract.lock.json`.
2. Adapt `capabilities.py` (and `USED_BY` if dependencies change), run `uv run pytest`.
3. Keep reading the result shapes of every version in the supported range, with a test for each, and see in the release
   notes what else is new for the facade. Move the range here, in `thalamus.toml.example` and `docs/operations.md`.
4. `thal upstream accept <name>`, then commit the lock file together with the adapter change.

The lock pins only the upstream tools the facade uses (`USED_BY`) and the server version. A changed
or missing upstream tool adds an `upstream_drift` warning to every result of the source; no facade
tool is hidden, calls that depend on a missing upstream tool fail.
