# knowledge-proxy

One MCP endpoint for all memory sources of my agents. Only the proxy holds upstream credentials;
clients get their own tokens and scopes. Every result is labeled with its source and a trust level.
Design: `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md`.

Sources: Hindsight (`explore`, `recall`, `reflect`, `pages_tree`, `pages_search`, `pages_read`; `recall` and `reflect`
with `sources=true` add the memories a result is based on, see `src/thalamus/sources/hindsight/README.md`) and
git wikis (`search`, `read`, `list`, `check`, `history`; `read` with `at` returns a page as it was at a date or commit;
hybrid search with optional embeddings and reranker, see `src/thalamus/sources/wiki/README.md`). With a write
`mode` a wiki also gets `propose` (pull requests) or `write` (direct commits), see "Wiki write tools". LightRAG
collections are read-only sources (`search`, `ask`, `documents`), see `src/thalamus/sources/lightrag/README.md`.
`memory_search_all` searches every source a client may read at once, see "Searching all sources".

## Development

```bash
uv sync
uv run pytest
```

Local run against a real Hindsight (the copied config is git-ignored; the example does not start unchanged on purpose):

```bash
cp config.example.toml knowledge-proxy.local.toml
uv run thalamus token new laptop
```

Then edit `knowledge-proxy.local.toml`: `host = "127.0.0.1"`; keep a single `[clients.laptop]` with the printed hash; in `[sources.hindsight]` set `url` to your Hindsight MCP endpoint and replace `token_file` with `token_env = "KP_HINDSIGHT_TOKEN"`; in `[sources.facts_wiki]` replace `token_file` with `token_env = "KP_FACTS_WIKI_TOKEN"` (a Forgejo token with `read:repository`; with a write `mode` it needs `write:repository`); in `[semantic]` replace `rerank_token_file` with `rerank_token_env = "KP_RERANK_TOKEN"`. `[sources.stories]` is the LightRAG example: delete it (or comment it out) together with the `stories:read` scopes unless you run LightRAG (an unknown scope stops the server); otherwise set `url` (natively e.g. `http://127.0.0.1:20005`) and replace `token_file` with `token_env = "KP_LIGHTRAG_TOKEN"` (export it with the others). `[search_all]` needs `[semantic]`: without `[semantic]` delete it together with the `memory:read` scopes.

```bash
export THALAMUS_CONFIG=knowledge-proxy.local.toml KP_HINDSIGHT_TOKEN=<hindsight token> KP_FACTS_WIKI_TOKEN=<forgejo token> KP_RERANK_TOKEN=<llama-server api key>
uv run thalamus smoke
uv run thalamus serve
```

After hardening, Hindsight is reachable from the Mini only through `-p 127.0.0.1:30007:8888`. Run
`thalamus smoke`, `thalamus upstream diff/accept` and the local tests on the Mini with
`url = "http://127.0.0.1:30007/mcp/knowledge/"` (or from the laptop through an SSH tunnel to that
port, untested). The first `thalamus smoke` exits 2 ("no contract lock") until the lock is accepted and
committed.

Connect Claude Code (with a 10-minute timeout, see "Clients and slow tools"). Read the token into a
variable first, so it stays out of the shell history:

```bash
read -rs "KP_TOKEN?Token: "
```

```bash
claude mcp add-json knowledge-proxy "{\"type\": \"http\", \"url\": \"http://127.0.0.1:8000/mcp\", \"headers\": {\"Authorization\": \"Bearer $KP_TOKEN\"}, \"timeout\": 600000}"
```

## Commands

| Command | Purpose |
|---|---|
| `thalamus serve` | run the MCP server (`/mcp`, Streamable HTTP) |
| `thalamus smoke` | one test query per source; exit 0 ok, 1 failure, 2 warnings |
| `thalamus token new <client>` | create a client token (shown once) and its hash |
| `thalamus upstream diff <source>` | drift report against the contract lock (exit 2 if an update is due) |
| `thalamus upstream accept <source>` | write the lock: server version and the upstream tools the facade uses (dev only) |
| `thalamus validate <repo> [--changed-since SHA] [--format md\|json]` | check a wiki clone against its `wiki-schema.toml` (no config needed) |

### Exit codes

| Command | 0 | 1 | 2 |
|---|---|---|---|
| `thalamus serve` | clean shutdown (also on SIGTERM/SIGINT) | config error, unusable data dir | — |
| `thalamus smoke` | all sources OK | a source failed, or no sources configured | warnings only (e.g. drift, no lock, validator errors in a wiki) |
| `thalamus upstream diff` | lock matches | config error, upstream unreachable, no contract | facade update due, or no lock yet |
| `thalamus upstream accept` | lock written | config error, upstream unreachable, no contract, lock not writable | — |
| `thalamus validate` | no errors (warnings and infos allowed) | errors found, `wiki-schema.toml` missing, a symlink or invalid, `--changed-since` unusable (no git clone, bad revision) | — |
| `thalamus token new` | token created | invalid client name | — |

argparse usage errors also exit 2; a port already in use makes uvicorn exit 3. Ctrl-C in `smoke`/`upstream` exits 130.

## Clients and slow tools

`hindsight_explore` and `hindsight_reflect` can take minutes (`explore` up to 150 s with the
defaults), a LightRAG source's `<name>_ask` about 40 s. How each client copes:

- **Claude Desktop** (and bridges via `npx mcp-remote`) cancels every request after 60 s. Give it
  its own token and client with `wait = "40s"` (see `config.example.toml`): a call still running
  after 40 s returns a job ticket instead (`Job k7m2qx: hindsight_reflect is still running …`).
  The job keeps running in the proxy; the model fetches the result with `fetch_result(job=…)`, or
  you ask later for "result k7m2qx". `fetch_result()` without a code lists your jobs. Once one
  client has `wait`, every client sees `fetch_result`; it only ever shows the caller's own jobs.
- **Claude Code** (native HTTP) needs no `wait`, but a long per-server `timeout` in milliseconds
  (600000 in the command under Development); otherwise its HTTP requests end after 60 s. Calls
  over 2 min move to the background in Claude Code itself.
- **Hermes** (`hermes-agent`) has its own per-server tool timeout and needs no `wait`:

  ```yaml
  # ~/.hermes/config.yaml
  mcp_servers:
    knowledge_proxy:
      url: "http://<proxy address>:<port>/mcp"
      headers:
        Authorization: "Bearer ${KP_TOKEN}"   # KP_TOKEN in ~/.hermes/.env
      timeout: 300                            # explore worst case is 150 s
  ```

Job limits in `[server]` (defaults): `job_ttl = "1h"` (a finished result stays fetchable this
long), `max_running_jobs = 3` (calls running at once per client with `wait`, including those still
inside `wait`; further calls fail with "too many running jobs" until one has ended), `max_jobs = 20`
(per client; the oldest finished job is dropped). Jobs live only in
memory: a restart cancels running jobs and forgets results. Design:
`docs/superpowers/specs/2026-10-06-slow-tool-tickets-design.md`.

## Searching all sources

With `[search_all]` (it needs `[semantic]`) clients with the scope `memory:read` get `memory_search_all`. It asks
every source the client may read (`<source>:read`, up to `max_trust`) in parallel, reranks all hits together with
the `[semantic]` reranker and shows each hit's best-matching window of `rerank_max_chars` with its source, trust,
date and `score`. The `purpose` in `[search_all]` tells agents when to use it: when no source clearly fits a
question. The tools of each source stay the way to follow up. Design: spec §11a.

- What each source contributes: a wiki its hybrid search (10 hits, whole sections), Hindsight `recall` with budget
  `mid` and 2000 tokens, a LightRAG collection its `search` in mode `mix`, so every call also reaches LightRAG's LLM.
- A source that fails or does not answer within `timeout` becomes a warning (`source_failed`, `source_timeout`);
  if the common rerank fails, the hits come in trust order, alternating between sources (`semantic_unavailable`).
- A call takes at most `timeout` + `rerank_timeout` (default 35 s); a client whose `wait` is shorter gets a job ticket.
- A hit longer than its share of `rerank_texts` keeps the windows with the most words of the query (words of at least
  4 characters, also inside a compound; a word that occurs in fewer windows of the hit counts more, one in every
  window counts nothing; no query word: the first windows), so the relevant part of a long wiki section is the one
  reranked and shown. Optional `source_min_score`: each source that answered but has no hit among
  the `limit` results gets its best hit in (replacing the lowest result of a source with several) if it scores at
  least this; the scale depends on the reranker (`0.1` suits bge-reranker-v2-m3 via vLLM/LiteLLM, scores 0-1).
- For a slow reranker: lower `rerank_texts` (and `[semantic] rerank_max_chars`), raise `timeout` and
  `rerank_timeout`. Every call writes one info line to the server log: time and hits per source, rerank texts and
  time; never the query.

## Deployment (Apple Container)

```bash
container build -t knowledge-proxy:0.1.0 .
container run -d --init --name knowledge-proxy \
  --network ai_shared --network ai_internal \
  -p 0.0.0.0:<port>:8000 -m 512M \
  -v kp-data:/data \
  -v /path/to/config:/config:ro \
  -v /path/to/secrets:/run/secrets:ro \
  knowledge-proxy:0.1.0
```

- **`--init`.** `thalamus serve` runs git subprocesses; an init process reaps them (PID 1 would not).
- **Mounted files.** `/path/to/config/thalamus.toml` (a copy of `config.example.toml` with
  real hashes and `url`), `/path/to/secrets/hindsight_token` (the Hindsight API key),
  `/path/to/secrets/facts_wiki_token` (Forgejo token: `read:repository`, `write:repository` with a
  write `mode`),
  `/path/to/secrets/reranker_token` (llama-server API key) and
  `/path/to/secrets/lightrag_token` (LightRAG API key, only with a LightRAG source). All must be readable by uid 10001
  (`thalamus`, the user the image runs as); secrets must be printable ASCII (no BOM, no line break
  inside). Alternative to the secrets mount: pass a token with
  `-e KP_HINDSIGHT_TOKEN=…` and use `token_env = "KP_HINDSIGHT_TOKEN"` instead of `token_file`
  (likewise for the wiki, the reranker and LightRAG).
- **Data volume.** A fresh named volume may be root-owned. If `thalamus serve` reports "cannot create the
  call log directory", fix it once:
  `container run --rm -u 0 --entrypoint chown -v kp-data:/data knowledge-proxy:0.1.0 10001 /data`
- **After start:** `container logs knowledge-proxy`, then
  `container exec knowledge-proxy env THALAMUS_DATA_DIR=/tmp/kp-smoke thalamus smoke`. With its own data directory the
  smoke clones the wikis afresh into the container's `/tmp` and leaves the server's mirrors alone (see "Wiki
  check" under Operations notes). `container exec knowledge-proxy ps` shows the init process as PID 1, `thalamus` as
  PID 2.
- **Networks.** The first network (`ai_shared`) carries the published port and egress; Hindsight and
  LightRAG are reached by container name via `ai_internal`. If a host process or a web UI on the host needs
  their ports, publish them on `127.0.0.1` only; the proxy never uses those host ports (from inside a
  container a port bound to the host's `127.0.0.1` is not reachable).

> **DNS fallback.** Bare hostnames may not resolve across custom networks (apple/container#1809).
> If `thalamus smoke` cannot reach `hindsight`, take the container's IP from `container inspect hindsight`
> and put it into `url` (`http://<ip>:8888/mcp/knowledge/`).

**Local test with Docker.** The same image and mounts; a fresh named volume takes the owner of `/data`
from the image, so the `chown` above is not needed. Without the custom networks every `url` in the config
must be reachable from the container (a LAN address instead of `hindsight`).

```bash
docker build -t knowledge-proxy:dev .
docker run -d --init --name knowledge-proxy \
  -p 127.0.0.1:8000:8000 -m 512m \
  -v kp-data:/data \
  -v /path/to/config:/config:ro \
  -v /path/to/secrets:/run/secrets:ro \
  knowledge-proxy:dev
docker exec knowledge-proxy env THALAMUS_DATA_DIR=/tmp/kp-smoke thalamus smoke
```

## Windows

Built, not yet tried there; the tests run on macOS only. Prerequisite: Git for Windows (`git` on `PATH`).
`uv tool install .` in a checkout fetches Python 3.14 itself and installs `thalamus`; then run it as in "Development".
On Windows every git call gets `-c core.longpaths=true` (the proxy ignores git's system config, where Git for
Windows sets it), a git call that times out ends with its helpers through `taskkill /T /F`, and a clone that is
replaced goes away despite git's read-only object files.

## Hardening and migration checklist

Do the items of every source you use, then Hermes, Clients, Rotation and Verify.

**Hindsight**
- [ ] Container only in `ai_internal`; no LAN port. If a host process (e.g. the pipeline) needs
      access: `-p 127.0.0.1:30007:8888`. Its web UI, if used, on `127.0.0.1` as well.
- [ ] `HINDSIGHT_API_MCP_ENABLED_TOOLS` limited to read tools; the proxy needs `recall`, `reflect`, `get_knowledge_base_tree`, `search_knowledge_base` and `get_knowledge_page` (the exact upstream tool definitions are pinned in `contract.lock.json`).
- [ ] Rotate the API key; the new key goes only to the proxy and the pipeline (and to the web UI's
      `HINDSIGHT_CP_DATAPLANE_API_KEY`, if set).

**LightRAG**
- [ ] Bound to `127.0.0.1` natively, only `ai_internal` in a container, no LAN port; for its WebUI on the
      host publish `-p 127.0.0.1:<port>:9621`. The WebUI cannot be secured as well as the API.
- [ ] `LIGHTRAG_API_KEY` set and `WHITELIST_PATHS=/health` (otherwise `/api/*` is open without auth; check:
      `/api/tags` without key → 401 or 403). Only the proxy and you as admin have the key; rotate a key used
      during development.
- [ ] `/openapi.json` stays reachable for the proxy (with the key is enough): the drift check reads it.
- [ ] Several workspaces in one container share one key: only the proxy's scopes keep them apart. `thalamus smoke`
      warns if LightRAG ignores an instance's `workspace` (same documents as the default workspace).

**Forgejo**
- [ ] Wiki repos private.
- [ ] Every Forgejo token of the proxy belongs to a bot user without admin rights that is a collaborator on
      the wiki repos only (read; write only on wikis with a write `mode`). Forgejo tokens are scoped by
      category (`read:repository`, `write:repository`), not by repository: the bot's collaborator
      rights draw the line. One `token_*` per source; sources may share a token file; one bot per
      wiki if wikis must stay apart. A token of your own account reads all your private repos: replace it.
- [ ] Every wiki with a write `mode` has a valid `wiki-schema.toml` and `thalamus validate` reports no errors
      on it (see "Wiki write tools").
- [ ] `main` of the facts wiki (`pr_only`) protected by a branch protection rule: push disabled for the
      bot, required approvals ≥ 1 (without such a rule the bot, as a collaborator with write access,
      could merge its own pull requests); later the validator as status check.
- [ ] `main` of the agent wiki (`direct_write`): push allowed for the bot, no force push, no deletion.
- [ ] `thalamus smoke` with `forge` set: a bot user without write permission on the repository (the API's
      `permissions.push`, not branch protection) → error, with admin rights → warning. It sees the
      user's rights, not the token's scope: a token without `write:repository` shows only on the first
      push ("… (write permission or branch protection?)").

**Hermes**
- [ ] In `ai_shared`; remove Hindsight key and Forgejo token (Hermes never had LightRAG access); add the
      proxy token (for LightRAG `<name>:read` per instance); replace the memory skills with the proxy tools;
      routing hints from the replaced skills move into the `purpose` fields.
- [ ] Hermes uses `http://<proxy container IP in ai_shared or host LAN IP>:<port>/mcp`.

**Clients**
- [ ] Claude Desktop and phone: proxy URL with their own tokens; remove the old Hindsight
      token from `claude_desktop_config.json`. Claude Desktop gets its own client with `wait = "40s"`
      (`desktop` in `config.example.toml`), separate from Claude Code (see "Clients and slow tools").

**Rotation and leak check**
- [ ] All affected tokens rotated; search Hindsight and the Hermes logs for the old token strings.

**Verify from the Hermes container**
- [ ] Hindsight and LightRAG via LAN IP, gateway and container IP: must fail (from another LAN host too).
- [ ] Proxy without token: `curl -i http://<host>:<port>/mcp` → 401. With token: only the permitted
      tools are listed.

**Apple Container**
- [ ] Do not delete networks (bug #2051: tearing down a NAT network can break egress of others).

## Operations notes

- **Drift is a notice, nothing is hidden.** Every `drift_check_interval` (default 1 h) the proxy compares the upstream tools it uses with the lock. If one changed or disappeared, every result of that source carries an `upstream_drift` notice until the adapter and the lock are updated. Facade tools stay listed; calls of a tool whose upstream tool is gone fail with an upstream error.
- **One lock per adapter type.** `contract.lock.json` sits next to the adapter, so two `type = "hindsight"` (or `"lightrag"`) instances share it. Fine as long as they point at the same upstream version.
- **`thalamus upstream accept` is a repository action.** In the image the lock lives in read-only site-packages; run accept in the repo and rebuild.
- **Slow `explore` vs. client timeouts.** The worst case of `hindsight_explore` is `explore.timeout + timeout` (default 90 s + 60 s = 150 s). With a CPU reranker a Hindsight `recall` alone took about 30 s (1.6–2.0 s in the `memory_search_all` fan-out on 2026-10-14, 3.3 s in `thalamus smoke`), hence the 60 s default `timeout`, which stays for a slow reranker; with a faster reranker lower the values. Claude Desktop and bridges started via `npx mcp-remote` (TypeScript SDK) cancel every request after 60 s (measured: `explore` → `cancelled` at 60.0 s); with the earlier CPU reranker only `hindsight_recall` (~35 s) fit there, so they get `wait` and job tickets for the rest. Claude Code and Hermes get a long per-server timeout instead (see "Clients and slow tools").
- **Switching the reranker.** The defaults leave room for a slower reranker such as a local llama-server and fit a
  fast one (e.g. vLLM behind LiteLLM) too (`[semantic]` `rerank_candidates`/`rerank_max_chars`, `[search_all]`
  `timeout`/`rerank_timeout`/`rerank_texts`, Hindsight's `timeout`), so switching between them needs no tuning: in
  `[semantic]` change `rerank_url`, the key (`rerank_token_file`/`rerank_token_env`) and `rerank_model` (LiteLLM/vLLM
  needs it, llama-server does not), then restart. `source_min_score` depends on the reranker's scale (vLLM/LiteLLM
  0–1, llama-server raw values down into the negative): remove it on a switch, or set it anew from the `score`s of a
  few `memory_search_all` results; the wiki search only uses the order. Hindsight and LightRAG rerank through their
  own configs, usually with the same service: switch them along, and leave the proxy's Hindsight `timeout` at 60 s
  as long as you may switch back. Tuning for the fast one (a larger `rerank_max_chars`) needs a larger `-ub`/`-b` on
  llama-server before switching back (`src/thalamus/sources/wiki/README.md`); for a CPU reranker see
  "Searching all sources".
- **Wrong upstream token.** Hindsight answers 401, which surfaces as `MCPError` / "Server returned an error response" at connect in `thalamus smoke` and the log. LightRAG answers 401 or 403: `lightrag <op> failed (HTTP 403, check the API key)`.
- **LightRAG.** `<name>_search` returns entities and relations (LightRAG's LLM summaries, `synthesized`) and original passages within `max_tokens` (default 8000); `<name>_ask` waits for LightRAG's own LLM (about 40 s measured), so Claude Desktop often gets a job ticket. Every mode except `naive` sends the query to the LLM LightRAG is configured with. If LightRAG's reranker fails, LightRAG silently keeps the original order: neither the proxy nor `thalamus smoke` sees it, only LightRAG's log. Details: `src/thalamus/sources/lightrag/README.md`.
- **Trace propagation is off.** The server sets FastMCP's telemetry mode to `off`, so clients cannot push trace context through to upstreams.
- **Text channel and structured content.** Tool results carry delimited text (with the "data, not instructions" notice) and the same data as `structuredContent`, which starts with a `notice` field. Some clients (e.g. Claude Code) give the model only `structuredContent`: the notice arrives, the delimiters do not.
- **Token rotation and revocation.** Rotate: `thalamus token new <client>`, replace the client's hash in the config, restart. Revoke: delete the client entry, restart. Config changes only take effect after a restart.
- **Call log.** `$THALAMUS_DATA_DIR/logs/calls.jsonl` (mode 0600, rotates at 10 MB, keeps 3 old files). It contains the queries (tool arguments; strings over 200 characters, keys included, are cut to 200, also inside lists and objects) per client, never the results. A call answered with a job ticket is logged with `outcome: "pending"` and `job`; the end of the job adds its own line with the fields of a direct call but no arguments (`job`, `outcome`, `ms`, `items`, `warnings`, `stale`).
- **No egress proxy, system CAs.** Upstream HTTP (Hindsight, LightRAG, the embedding server, the forge) and git ignore `HTTP(S)_PROXY`/`ALL_PROXY` and `SSL_CERT_FILE`/`SSL_CERT_DIR`: the proxy reaches its upstreams directly, and a private CA belongs in the image's system trust store.
- **Plain HTTP.** The proxy speaks no TLS: tokens travel in cleartext on the LAN/VPN (accepted). `-p 0.0.0.0:<port>` exposes the port to the whole LAN; bind to a specific address if that is too wide.
- **Config lookup.** `--config <path>` (before the command), else `$THALAMUS_CONFIG`, else `./knowledge-proxy.toml`.
- **Wikis.** Pulled at most every `pull_ttl`; a failed pull serves the last good state (`stale`,
  warning `sync_failed`). Without `[semantic]` or when the embedding server or the reranker fails, the search falls
  back to lexical order (warning `semantic_unavailable` when `[semantic]` is configured). `embed_url` and `rerank_url`
  are full endpoints (`.../v1/embeddings`, `.../v1/rerank`), posted to as given. After a TEI model change restart
  the proxy. Details: `src/thalamus/sources/wiki/README.md`.
- **Wiki check.** After every new commit in a wiki's read mirror the proxy validates the whole wiki in the
  background with its `wiki-schema.toml` (the rules of `thalamus validate`; measured 41 ms for 74 pages, about 1 s for
  3,700). Once the run for the current commit has finished, search, read and list answers of the wiki carry the
  notice `wiki_issues` while it has errors (warnings alone give none) or when the check cannot run (invalid
  `wiki-schema.toml`, unexpected error). `<wiki>_check` lists the findings, errors first, at most 50 (then
  "… and N more"), and `thalamus smoke` reports errors as a warning (exit 2). For a fixed schedule run `thalamus smoke` from
  cron with its own data directory (`THALAMUS_DATA_DIR=/data/smoke thalamus smoke`; one extra clone per wiki on the first run):
  on the server's directory it is a second process fetching and resetting the server's own mirror, which can fail
  the server's sync (`sync_failed`) or, rarely, label another commit's errors with the server's HEAD until the
  next one. A wiki without `wiki-schema.toml` is not checked.
- **Egress dies after container churn.** Apple Container #2051: `container system stop && container system start` recovers it.

## Wiki format v2

Wiki pages start with YAML front matter (`type`, `updated`, optional `status: draft` and `tags`).
The wiki's own `wiki-schema.toml` defines page types per folder, required sections, expected fact
keys and the review age (spec §10). `thalamus validate <repo>` checks a clone against it (working tree):
Markdown report by default, `--format json` for programs. `--changed-since <sha>` checks only the
pages that differ between `<sha>` and `HEAD` plus the pages linking to them (all pages if
`wiki-schema.toml` changed); it needs a git clone and ignores uncommitted edits. For a PR branch pass
the merge base. Search, read and list do not judge pages by `wiki-schema.toml`: results carry `updated`,
drafts come back as `unverified`, and the wiki's `purpose` tells agents how old is too old. The wiki check
(see "Operations notes") validates the whole wiki in the background; `<wiki>_check` lists its findings.
With a write `mode` the write tools load `wiki-schema.toml` from the repository (its `ignore` and the validator)
and refuse every write without a valid one (see "Wiki write tools").

## Wiki write tools

Off by default. A wiki gets write tools only with `mode` in its source section **and** for clients
with the scope `<wiki>:write` (spec §9.6). A write `mode` needs `token_env` or `token_file` (one token
with `write:repository` for reads and writes); the server does not start without it.

- `mode = "pr_only"` → `<wiki>_propose(title, changes, description, base)`: one commit on a new
  branch `kp/<client>/<date>-<slug>-<hex>`, then a pull request on the `forge`
  (`forge = { type = "forgejo", api_url = "https://<host>/api/v1/repos/<owner>/<repo>" }`, required:
  the server does not start without it). Nothing changes on `main` until you merge.
- `mode = "direct_write"` → `<wiki>_write(message, changes, base)`: one commit pushed to the branch of
  an agent wiki; needs `trust = "unverified"` (or `external`). `forge` is optional here: only
  `thalamus smoke` uses it.

Every write needs a valid `wiki-schema.toml` in the repository, the facts wiki's too: without one every
write is refused. Errors that already exist on a changed page or on a page linking to it block a write
as well (no baseline yet), so run `thalamus validate` on the wiki before you switch a `mode` on.

`changes` is a list of `put` (whole page), `edit` (`old` → `new`; `old` must occur exactly once,
overlapping matches count), `move` and `delete`; at most `max_changes` (20) per call, every page that
`put` or `edit` writes at most `max_page_kb` (100 KB). Page paths follow the rules of `read`: a `.md`
file inside the wiki, no `..`, no `.git` in any letter case, no control or format characters; `./`, `//`
and a leading `/` are normalized away. Paths matching `ignore` (the source's or the `wiki-schema.toml`'s
globs, which are case-sensitive) or the repository's `.gitignore` are never written, nor is
`wiki-schema.toml`. After the commit the globs are checked once more against git's spelling of the
changed paths, so on a case-insensitive file system (macOS) `schema.md` cannot reach `SCHEMA.md`.
`base` (the `commit` of a read) refuses a change to a page that changed since. Before any push the
validator runs on the change (`--changed-since` semantics): errors block and come back in one answer,
warnings come along (and into the pull request).

Writes go through `$THALAMUS_DATA_DIR/wikis/<name>.write`, a clone of its own (never the read mirror), one
at a time per wiki; when that clone sees a newer commit than the read mirror, the next read pulls. A
client that gives up does not stop a write: it finishes, and its outcome shows only in the server log
(`container logs knowledge-proxy`), not in the call log. If opening the pull request fails after the
push, the branch stays and the error names it: open the pull request by hand (the proxy never deletes
branches). Like the mirror, a write killed by a server stop can leave a git lock file in
`<name>.write/.git/` (e.g. `index.lock`): remove it by hand if writes keep failing with "cannot update
the write clone".

## Upgrading an upstream deliberately

`thalamus upstream diff <source>` → adapt the adapter → tests → `thalamus upstream accept <source>` → commit.
Run it where the upstream is reachable (on the Mini: Hindsight via `127.0.0.1:30007`, see Development;
LightRAG via its `url`). Details: `src/thalamus/sources/hindsight/README.md` and
`src/thalamus/sources/lightrag/README.md`. Adding a source: `docs/extending.md`.
