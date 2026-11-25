# Source: LightRAG

Read-only adapter for a LightRAG server (HKUDS/LightRAG, tested with 1.5.7, API version `0344`): one source per
collection, `lightrag = "<connection>"` naming a `[lightrag.*]` connection (`url`, the key as token), with an optional
`workspace`. Design: V1 spec §8a.

| Facade tool | Upstream | Notes |
|---|---|---|
| `<name>_search` | `POST /query/data` | context without an LLM answer: entities and relations (LLM summaries from ingestion, `synthesized`) and original passages; `mode` local/global/hybrid/naive/mix (no `bypass`), size budget `max_tokens` |
| `<name>_ask` | `POST /query` | LightRAG's own LLM answers with the files it used; slow (about 40 s measured) |
| `<name>_documents` | `POST /documents/paginated` | first 200 documents by file name: status, size, chunks, indexed date, first lines |

REST over `httpx2`, a short-lived client per call, no redirects and no proxy settings from the environment: the
key (`X-API-Key`) goes to `url` only, no client header goes upstream. `workspace` adds the header
`LIGHTRAG-WORKSPACE`. Upstream error texts go to the log only; clients get `lightrag <op> failed (...)`.

## Result shape

- `search` items carry `meta.kind` (`entity`, `relation`, `passage`). Entities and relations carry `files` (one
  string, `; ` between files) and `indexed` (the ingestion date, not the date of the content); passages carry
  `file`, the one file they come from, and no date.
- LightRAG's own budget (`max_total_tokens` and its entity and relation shares) keeps answers small (measured
  with `mix`: 8000 tokens gave 6 entities, 10 relations, 2 passages, 24,000 characters; 4000 tokens no passage at
  all, because LightRAG keeps part of the budget for its own prompt). Thalamus also caps the content at 4
  characters per token and drops results from the end (notice `truncated`).
- Every mode except `naive` sends the query to the LLM LightRAG is configured with. `memory_search_all` (spec
  §11a) uses `search` in mode `mix` with the configured `max_tokens`, so each of its calls reaches that LLM too.

## Upgrading LightRAG deliberately

1. `thalamus upstream diff <name>` shows what changed in the three pinned operations against `contract.lock.json`
   (request and response schemas from `/openapi.json`, `$ref`s resolved).
2. Adapt `capabilities.py` (and `USED_BY` if dependencies change), run `uv run pytest`.
3. `thalamus upstream accept <name>`, then commit the lock file together with the adapter change.

All LightRAG instances share the lock: fine as long as they run the same LightRAG version. A changed or
missing operation adds an `upstream_drift` notice to every result of the source; no tool is hidden.
`/openapi.json` must stay reachable for Thalamus (with the key is enough).
