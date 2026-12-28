# Operations

## Commands

| Command | Purpose |
|---|---|
| `thalamus app` | run the local app: its pages and `/mcp` on `127.0.0.1`, `/mcp` on every address with `[server] host = "0.0.0.0"` ([app.md](app.md)) |
| `thalamus serve` | run the MCP server (`/mcp`, Streamable HTTP) |
| `thalamus smoke` | one test query per source; exit 0 ok, 1 failure, 2 warnings |
| `thalamus token new <client>` | create a client token (shown once) and its hash; for `serve` (under `app` tokens come from the page Access) |
| `thalamus upstream diff <source>` | drift report against the contract lock (exit 2 if an update is due) |
| `thalamus upstream accept <source>` | write the lock: server version and the upstream tools the facade uses (dev only) |
| `thalamus validate <repo> [--changed-since SHA] [--format md\|json]` | check a wiki clone against its `wiki-schema.toml` (no config needed) |

`--config PATH` stands before the command for `serve`, `smoke` and `upstream`, and after it for `app` (see "Two
modes" in [architecture.md](architecture.md)).

### Exit codes

| Command | 0 | 1 | 2 |
|---|---|---|---|
| `thalamus app` | the app has quit, handed over to a running app, after `--quit` and `--url` | only `--url` when no app of the instance runs | start errors: instance cannot be opened, config error, port taken, another start holds the lock and does not answer within 20 s, `--quit` does not see the app end within 15 s; a start, `--quit` or `--url` while an app runs whose key `secrets/app.secret` is gone |
| `thalamus serve` | clean shutdown (also on SIGTERM/SIGINT) | config error (also two clients with the same token), call log directory cannot be created | — |
| `thalamus smoke` | all sources OK | config error, a source failed, or no sources configured | warnings only (e.g. drift, no lock, validator errors in a wiki) |
| `thalamus upstream diff` | lock matches | config error, upstream unreachable, no contract | facade update due, or no lock yet |
| `thalamus upstream accept` | lock written | config error, upstream unreachable, no contract, lock not writable | — |
| `thalamus validate` | no errors (warnings and infos allowed) | errors found, `wiki-schema.toml` missing, a symlink or invalid, `--changed-since` unusable (no git clone, bad revision) | — |
| `thalamus token new` | token created | invalid client name | — |

The commands without a running server (`smoke`, `upstream`, `validate`, `token new`) send only fixed probe texts, so
their output and log show foreign texts (an upstream's answer) in full; `[server] log_queries` need not be on.

argparse usage errors also exit 2. Under `serve` a port already in use makes uvicorn exit 3 (under `app` it is
exit 2). Ctrl-C in `smoke`/`upstream` exits 130.

## Hardening checklist

Do the items of every source you use, then Hermes, Clients, Rotation and Verify.

**Hindsight**
- [ ] Container only in `ai_internal`; no LAN port. If a host process (e.g. Spine) needs
      access: `-p 127.0.0.1:30007:8888`. Its web UI, if used, on `127.0.0.1` as well.
- [ ] `HINDSIGHT_API_MCP_ENABLED_TOOLS` limited to read tools; Thalamus needs `recall`, `reflect`, `get_page_tree`,
      `search_pages` and `get_page` (Hindsight 1.2.1 or later; the exact upstream tool definitions are pinned in
      `contract.lock.json`).
- [ ] Rotate the API key, then put the new key in Thalamus's token file (taken over live; restart only if it comes
      from an environment variable); the new key goes only to Thalamus and Spine (and to the web UI's
      `HINDSIGHT_CP_DATAPLANE_API_KEY`, if set).

**LightRAG**
- [ ] Bound to `127.0.0.1` natively, only `ai_internal` in a container, no LAN port; for its WebUI on the
      host publish `-p 127.0.0.1:<port>:9621`. The WebUI cannot be secured as well as the API.
- [ ] `LIGHTRAG_API_KEY` set and `WHITELIST_PATHS=/health` (otherwise `/api/*` is open without auth; check:
      `/api/tags` without key → 401 or 403). Only Thalamus and you as admin have the key; rotate a key used
      during development, then put the new key in Thalamus's token file (taken over live; restart only if it comes
      from an environment variable).
- [ ] `/openapi.json` stays reachable for Thalamus (with the key is enough): the drift check reads it.
- [ ] Several workspaces in one container share one key: only the rights in Thalamus keep them apart.
      `thalamus smoke` warns if LightRAG ignores a source's `workspace` (same documents as the default workspace).

**Forgejo**
- [ ] Wiki repos private.
- [ ] Every Forgejo token of Thalamus belongs to a bot user without admin rights that is a collaborator on
      the wiki repos only (read; write only on wikis where agents write, `agents = true` in `_meta/wiki.toml`). Forgejo tokens are limited by
      category (`read:repository`, `write:repository`), not by repository: the bot's collaborator
      rights draw the line. One token per wiki connection (a source may set its own); one bot per wiki if wikis
      must stay apart. A token of your own account reads all your private repos: replace it.
- [ ] Every wiki has `_meta/wiki.toml` with a valid `maintainer` (`<wiki>_check` reports `SETTINGS` otherwise);
      for a wiki Spine does not write, see "A wiki without Spine" in [tools.md](tools.md).
- [ ] Every wiki with `agents = true` has a valid `wiki-schema.toml` and `thalamus validate` reports no errors
      on it (see "Wiki write tools" in [tools.md](tools.md)).
- [ ] A wiki agents must not write: no token with write rights for Thalamus (read only), or `agents` not set in its
      `_meta/wiki.toml`. Thalamus keeps agents off every page that is not an agent page, but a bot with write
      rights could push anything: the repository's rights are the outer line.
- [ ] `main` of a wiki with `agents = true`: push allowed for the bot, no force push, no deletion.
**GitLab and GitHub**
- [ ] The same rules: wiki repos private, one token per wiki connection of a user (or bot) without admin rights.
      GitLab: a project token or a member with the role Developer, with `read_repository` (read) or `api` and
      `write_repository` (write); Maintainer and Owner count as admin. GitHub: a fine-grained token limited to the
      wiki repository, Contents: Read (read) or Read and write (write); the owner
      of a personal repository is always admin, so the warning stays until the agent gets an account of its own.
- [ ] GitLab, a wiki with `agents = true`: GitLab protects `main` against Developers by default, while `thalamus
      smoke` counts Developer as "push allowed" (it sees the role, not the branch protection). Allow Developers to
      push to that wiki's branch, or the first write fails.

- [ ] `thalamus smoke` on a wiki with a token: a bot user without write permission on the repository (the API's
      `permissions.push`, not branch protection) → warning "…; <wiki>_write will fail" if the wiki allows agents
      (`agents = true`; else a read-only token is fine), with admin rights → warning. It
      sees the user's rights, not the token's scope: a token without `write:repository` shows only on the first
      push ("… (write permission or branch protection?)").

**Hermes**
- [ ] In `ai_shared`, with a Thalamus token of its own (under `serve` its own `[clients.<name>]`) and a right on
      each source it may use, e.g. `read = ["hindsight", "facts_wiki"]`; every LightRAG collection is a source of
      its own. Routing hints belong in the sources' `purpose` fields.
- [ ] Hermes uses `http://<Thalamus container IP in ai_shared or host LAN IP>:<port>/mcp` (see
      [clients.md](clients.md)).

**Clients**
- [ ] Claude Desktop and phone: the Thalamus URL with tokens of their own. Claude Desktop gets its own token with
      `wait`, separate from Claude Code (see "Clients and slow tools" in [clients.md](clients.md)).

**Rotation and leak check**
- [ ] Upstream tokens that ever sat in a client rotated (token files are taken over live, `*_env` needs a
      restart); search Hindsight and the Hermes logs for the old token strings.

**Verify from the Hermes container**
- [ ] Hindsight and LightRAG via LAN IP, gateway and container IP: must fail (from another LAN host too).
- [ ] Thalamus without token: `curl -i http://<host>:<port>/mcp` → 401. With token: only the permitted
      tools are listed.

**Logs**
- [ ] `[server] log_queries` stays off (the default) whenever others use the app or the server: with it the call log
      keeps who asked what, and the app log foreign texts that may echo a question (see "Call log" and "App log"
      below). Turning it off later leaves the lines written so far as they are.
- [ ] Nothing to do for requests: `thalamus serve` and `thalamus app` turn uvicorn's access log off (a request line
      names the client's address and the path).

**Apple Container**
- [ ] Do not delete networks (bug #2051: tearing down a NAT network can break egress of others).

## Operations notes

- **Drift is a notice, nothing is hidden.** Every `drift_check_interval` (default 1 h) Thalamus compares the upstream
  tools it uses with the lock. If one changed or disappeared, every result of that source carries an `upstream_drift`
  notice until the adapter and the lock are updated. Facade tools stay listed; calls of a tool whose upstream tool is
  gone fail with an upstream error.
- **macOS: Local Network permission.** macOS asks once per program whether it may reach the local network; uv's
  Python has no app bundle, so the permission belongs to the interpreter's file (listed as e.g. `python3.14`) and is
  asked again after every Python upgrade (started from a terminal, the terminal app holds it instead). While it is
  missing or denied, every connection to a private address fails with no route to the host. When a Hindsight or
  LightRAG source at a private IP address or a `.local` name (other DNS names are not looked up) fails that way, the
  page Sources says so under its "not reachable since" chip, and the app log says it once when the failure starts.
  Allow the entry under System Settings > Privacy & Security > Local Network.
- **One lock per adapter.** `contract.lock.json` sits next to the adapter, so all Hindsight sources share it (all
  LightRAG sources too). Fine as long as they point at the same upstream version.
- **`thalamus upstream accept` is a repository action.** In the image the lock lives in read-only site-packages; run
  accept in the repo and rebuild.
- **Slow `explore` vs. client timeouts.** The worst case of `hindsight_explore` is `explore.timeout + timeout`
  (default 90 s + 60 s = 150 s). With a CPU reranker a Hindsight `recall` alone took about 30 s (1.6–2.0 s in the
  `memory_search_all` fan-out on 2026-10-14, 3.3 s in `thalamus smoke`), hence the 60 s default `timeout`, which stays
  for a slow reranker; with a faster reranker lower the values. How clients cope: see "Clients and slow tools" in
  [clients.md](clients.md).
- **Switching the reranker.** The defaults leave room for a slower reranker such as a local llama-server and fit a
  fast one (e.g. vLLM behind LiteLLM) too (`[semantic]` `rerank_candidates`/`rerank_max_chars`, `[search_all]`
  `timeout`/`rerank_timeout`/`rerank_texts`, Hindsight's `timeout`), so switching between them needs no tuning: in
  `[semantic]` change `rerank_url`, the key (`rerank_token_file`/`rerank_token_env`) and `rerank_model` (LiteLLM/vLLM
  needs it, llama-server does not), then save; a change of `[semantic]` rebuilds every source (see "The live state"
  in [architecture.md](architecture.md)). `source_min_score` depends on the reranker's scale (vLLM/LiteLLM 0–1,
  llama-server raw values down into the negative): remove it on a switch, or set it anew from the `score`s of a few
  `memory_search_all` results; the wiki search only uses the order. Hindsight and LightRAG rerank through their own
  configs, usually with the same service: switch them along, and leave the Hindsight `timeout` of Thalamus at 60 s as
  long as you may switch back. Tuning for the fast one (a larger `rerank_max_chars`) needs a larger `-ub`/`-b` on
  llama-server before switching back (`src/thalamus/sources/wiki/README.md`); for a CPU reranker see "Searching all
  sources" in [tools.md](tools.md).
- **Wrong upstream token.** Hindsight answers 401, which surfaces as `MCPError` / "Server returned an error response"
  at connect in `thalamus smoke` and the log. LightRAG answers 401 or 403: `lightrag <op> failed (HTTP 403, check the
  API key)`.
- **LightRAG.** `<name>_search` returns entities and relations (LightRAG's LLM summaries, `synthesized`) and original
  passages within `max_tokens` (default 8000); `<name>_ask` waits for LightRAG's own LLM (about 40 s measured), so
  Claude Desktop often gets a job ticket. Every mode except `naive` sends the query to the LLM LightRAG is configured
  with. If LightRAG's reranker fails, LightRAG silently keeps the original order: neither Thalamus nor
  `thalamus smoke` sees it, only LightRAG's log. Details: `src/thalamus/sources/lightrag/README.md`.
- **Trace propagation is off.** The server sets FastMCP's telemetry mode to `off`, so clients cannot push trace
  context through to upstreams.
- **Text channel and structured content.** Tool results carry delimited text (with the "data, not instructions"
  notice) and the same data as `structuredContent`, which starts with a `notice` field. Some clients (e.g. Claude
  Code) give the model only `structuredContent`: the notice arrives, the delimiters do not.
- **Token rotation and revocation.** Under `serve`: rotate with `thalamus token new <client>` and replace the hash in
  `[clients.<client>]`; revoke by deleting the block. Both take effect when the file is saved (see "The live state"
  in [architecture.md](architecture.md)). Under `app`: make a new token on the page Access and delete the old one
  there; a deleted token is refused from the next request on.
- **Upstream tokens.** New content in the same token file is picked up within 2 s; a token from an environment
  variable at the next start.
- **Call log.** `logs/calls.jsonl` in the data directory: `$THALAMUS_DATA_DIR/logs/calls.jsonl` under `serve`,
  `<instance>/data/logs/calls.jsonl` under `app` (its page Log reads it). Mode 0600, rotates at 10 MB, keeps 3 old
  files. One line per tool call, never results. Without `[server] log_queries` (the default) a line holds `ts`,
  `tool`, `source` (`null` for `memory_search_all` and `fetch_result`), `outcome` (`ok`, `error`, `cancelled`,
  `pending`), `error` (the failure's class), `items`, `warnings` (their codes), `stale`, `ms` and `job`: nothing about
  who asked what. With the switch a line adds `user` and `token` (under `serve` both are the client's name), `args`
  (the tool arguments; strings over 200 characters, keys included, are cut to 200, also inside lists and objects) and,
  for a source's error, `message`, its text (it may quote an argument, such as a page path). A call answered with a
  job ticket is logged with `outcome: "pending"` and `job`; the end of the job adds its own line with the same fields,
  never arguments. The switch takes effect at once, for the next call; lines written before stay as they are, but
  without the switch the page Log shows no `user`, `token`, `args` or `message` of any line.
- **App log.** Under `app` `logs/thalamus.log` of the instance (rotates at 1 MB, keeps 3 old files) and stderr; under
  `serve` stderr only (`container logs thalamus`). Spine, which starts the app, appends Thalamus' stderr to its own log.
  Without `[server] log_queries` no line holds a foreign text: an upstream's error or answer, git's output and an
  exception's message become `(hidden: [server] log_queries is off)` beside the error class, there are no tracebacks, a
  wiki push names only its commit SHA (not the branch, which carries the user's name and the title), and the first user
  is logged without a name. A tool call that fails unexpectedly is logged by Thalamus itself, by its class only without
  the switch. Three exceptions: warnings about rights that name users or clients of the config (they describe the
  configuration, not its use), a check from the page Sources, whose lines stay complete (it sends only fixed probe
  texts), and the commands without a running server (see "Commands"). With the switch the texts and tracebacks are back.
  Old log files stay as they are, and the page Log lists the app log's warnings and errors as written: a line from a
  time with the switch on keeps its text there until it is older than 24 hours.
- **No egress proxy, system CAs.** Upstream HTTP (Hindsight, LightRAG, the embedding server, the forge) and git ignore
  `HTTP(S)_PROXY`/`ALL_PROXY` and `SSL_CERT_FILE`/`SSL_CERT_DIR`: Thalamus reaches its upstreams directly, and a
  private CA belongs in the image's system trust store.
- **Plain HTTP.** Thalamus speaks no TLS: tokens travel in cleartext on the LAN/VPN (accepted). `-p 0.0.0.0:<port>`
  exposes the port to the whole LAN; bind to a specific address if that is too wide.
- **Wikis.** Pulled at most every `pull_ttl`; a failed pull serves the last good state (`stale`, warning
  `sync_failed`). Without `[semantic]` or when the embedding server or the reranker fails, the search falls back to
  lexical order (warning `semantic_unavailable` when `[semantic]` is configured). `embed_url` and `rerank_url` are
  full endpoints (`.../v1/embeddings`, `.../v1/rerank`), posted to as given. After a TEI model change restart
  Thalamus. Details: `src/thalamus/sources/wiki/README.md`.
- **Wiki check.** After every new commit in a wiki's read mirror Thalamus validates the whole wiki in the background
  with its `wiki-schema.toml` (the rules of `thalamus validate`; measured 41 ms for 74 pages, about 1 s for 3,700).
  Once the run for the current commit has finished, search, read and list answers of the wiki carry the notice
  `wiki_issues` while it has errors (warnings alone give none) or when the check cannot run (invalid
  `wiki-schema.toml`, unexpected error). `<wiki>_check` lists the findings, errors first, at most 50 (then "… and N
  more"), and `thalamus smoke` reports errors as a warning (exit 2). For a fixed schedule run `thalamus smoke` from
  cron with its own data directory (`THALAMUS_DATA_DIR=/data/smoke thalamus smoke`; one extra clone per wiki on the
  first run): on the server's directory it is a second process fetching and resetting the server's own mirror, which
  can fail the server's sync (`sync_failed`) or, rarely, label another commit's errors with the server's HEAD until
  the next one. A wiki without `wiki-schema.toml` is not checked.
- **Egress dies after container churn.** Apple Container #2051: `container system stop && container system start`
  recovers it.

## Upgrading an upstream deliberately

`thalamus upstream diff <source>` → adapt the adapter → tests → `thalamus upstream accept <source>` → commit.
Run it where the upstream is reachable: LightRAG via its `url`; Hindsight, after hardening, only on its own host
through `-p 127.0.0.1:30007:8888`. There (on the Mini) run `thalamus smoke`, `thalamus upstream diff/accept` and the
local tests with `url = "http://127.0.0.1:30007"` in the `[hindsight.*]` connection (or from the laptop through an
SSH tunnel to that port, untested). Details: `src/thalamus/sources/hindsight/README.md` and
`src/thalamus/sources/lightrag/README.md`. Adding a source kind: [extending.md](extending.md).
