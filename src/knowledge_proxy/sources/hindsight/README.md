# Source: Hindsight

Read-only adapter for a bank-scoped Hindsight MCP endpoint (`/mcp/<bank>/`).

| Facade tool | Upstream | Notes |
|---|---|---|
| `<name>_explore` | reflect → recall | reflect-first: orienting reflect (budget low), then recalls of the suggested queries (budget mid, `prefer_observations`: world facts an observation already restates are left out); falls back to a direct recall. The budgets and `prefer_observations` are config defaults (`explore.reflect_budget`, `explore.followup_budget`, `explore.prefer_observations`); the latest individual facts come from `<name>_recall` |
| `<name>_recall` | recall | no LLM, fast; `meta.date` is `occurred_start`, else `mentioned_at`; observations also get `meta.updated` = `mentioned_at` (their last revision; their `occurred_*` is the period they cover) |
| `<name>_reflect` | reflect | LLM synthesis, budget capped at low/mid |

Upstream calls use a plain `fastmcp.Client` with the facade's own token; no client header is
forwarded. Hindsight reports errors as `{"error": ...}` results; the adapter raises `SourceError`.

## Upgrading Hindsight deliberately

1. `kp upstream diff <name>` shows what changed against `contract.lock.json`.
2. Adapt `capabilities.py` (and `USED_BY` if dependencies change), run `uv run pytest`.
3. `kp upstream accept <name>`, then commit the lock file together with the adapter change.

The lock pins only the upstream tools the facade uses (`USED_BY`) and the server version. A changed
or missing upstream tool adds an `upstream_drift` warning to every result of the source; no facade
tool is hidden, calls that depend on a missing upstream tool fail.
