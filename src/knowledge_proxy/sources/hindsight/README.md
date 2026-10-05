# Source: Hindsight

Read-only adapter for a bank-scoped Hindsight MCP endpoint (`/mcp/<bank>/`).

| Facade tool | Upstream | Notes |
|---|---|---|
| `<name>_explore` | reflect → recall | reflect-first: orienting reflect (budget low), then recalls of the suggested queries (budget mid); falls back to a direct recall. The budgets are config defaults (`explore.reflect_budget`, `explore.followup_budget`) |
| `<name>_recall` | recall | no LLM, fast |
| `<name>_reflect` | reflect | LLM synthesis, budget capped at low/mid |

Upstream calls use a plain `fastmcp.Client` with the facade's own token; no client header is
forwarded. Hindsight reports errors as `{"error": ...}` results; the adapter raises `SourceError`.

## Upgrading Hindsight deliberately

1. `kp upstream diff <name>` shows what changed against `contract.lock.json`.
2. Adapt `capabilities.py` (and `USED_BY` if dependencies change), run `uv run pytest`.
3. `kp upstream accept <name>`, then commit the lock file together with the adapter change.

A changed upstream tool keeps working but adds an `upstream_drift` warning to every result of the
source; a missing upstream tool disables the facade tools that depend on it.
