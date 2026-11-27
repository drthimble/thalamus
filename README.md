# Thalamus

One MCP endpoint (`/mcp`) for the memory of your agents: Hindsight banks, git wikis and LightRAG collections. Only
Thalamus holds the upstream tokens; clients get tokens of their own and see only the sources they may use. Every
result is labeled with its source and a trust level.

This is V2 (branch `v2/develop`). `main` is V1; V2 does not load a V1 config, and there is no migration.
Design: V2 (modes, configuration, rights, live changes, app)
`docs/superpowers/specs/2026-11-25-v2-oberflaeche-config-design.md`, V1 (tools, results, trust)
`docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md`.

Each source offers tools named after it (`<source>_<tool>`, e.g. `facts_wiki_search`). Hindsight: `explore`,
`recall`, `reflect`, `pages_tree`, `pages_search`, `pages_read`; `recall` and `reflect` with `sources=true` add the
memories a result is based on, see `src/thalamus/sources/hindsight/README.md`. Git wikis: `search`, `read`, `list`,
`check`, `history`; `read` with `at` returns a page as it was at a date or commit; hybrid search with optional
embeddings and reranker, see `src/thalamus/sources/wiki/README.md`. With a write `mode` a wiki also gets `propose`
(pull requests) or `write` (direct commits), see "Wiki write tools". LightRAG collections are read-only (`search`,
`ask`, `documents`), see `src/thalamus/sources/lightrag/README.md`. `memory_search_all` searches every source a
client may read at once, see "Searching all sources".

## Two modes

One program and one TOML file, two ways to run them:

| | `thalamus app` | `thalamus serve` |
|---|---|---|
| For | anyone, locally; started by hand or by Spine's card | headless runs: development, the container |
| Pages | four, in the browser | none |
| Users and tokens | users, groups and tokens in `thalamus.db` of the instance; `[clients.*]` is passed over unread (the Server card on Sources names them) | `[clients.*]` in the TOML, one token per client; no database |
| Address | always `127.0.0.1`; `[server] host` is passed over | `[server] host` (default `127.0.0.1`; `0.0.0.0` in the container) |
| Port | `[server] port`: default `8000`, the `thalamus.toml` the app creates sets `8700` | `[server] port`, default `8000` |
| Config | `thalamus.toml` in the instance folder, or `--config PATH` | `--config PATH`, else `$THALAMUS_CONFIG`, else `./thalamus.toml` |
| Data (clones, caches, call log) | `data/` in the instance folder | `$THALAMUS_DATA_DIR`, default `./data` |
| New client token | page Access | `thalamus token new <client>` |

Everything else is the same in both: configuration, `include`, rights, live changes, the MCP side, the call log.
For `serve`, `smoke` and `upstream`, `--config` stands before the command (`thalamus --config x.toml smoke`). For
`app` it follows the command and makes the folder of that file the instance, so `app` and `serve` can share one
file; `$THALAMUS_CONFIG` does not apply to `app`. `token new` and `validate` read no config.

## Quick start: thalamus app

```bash
uv tool install .    # in a checkout: installs the command thalamus (or: uv sync, then uv run thalamus app)
thalamus app
```

`thalamus app [--config PATH] [--include PATH] [--no-browser | --quit | --url]`:

- without options it serves the pages and `/mcp` on `127.0.0.1:<port>` and opens the browser; if the app of this
  instance runs already, it opens that one (not with `--no-browser`), prints its address and exits.
- `--config PATH`: the instance of that file (it must exist) instead of the user's instance folder.
- `--include PATH`: adds PATH to `include` of the instance's `thalamus.toml` unless it is there (a running app
  picks it up too).
- `--no-browser`: starts without opening the browser.
- `--quit`: stops the running app and waits until it has stopped (up to 15 s).
- `--url`: prints the start URL of the running app. `--quit` and `--url` create nothing.

The instance folder (without `--config`) is `~/Library/Application Support/thalamus` on macOS,
`%LOCALAPPDATA%\thalamus` on Windows, and `$XDG_DATA_HOME/thalamus` or `~/.local/share/thalamus` elsewhere. It holds
`thalamus.toml` (created on the first start with `[server] port = 8700`; the pages edit it and keep your comments),
`thalamus.db` (users, groups, token hashes), `secrets/` (mode 0700: the app's secret and upstream tokens pasted on
the pages), `data/` (wiki clones, caches, the call log `data/logs/calls.jsonl`) and `logs/` (`thalamus.log`).
Whenever the database has no user, the start creates one named after your OS account (`me` if that name breaks the
name rule) who reads `@all`.

The pages:

- **Sources**: own and included sources, one row each with chips for state (ready, warming up, error, "not reachable
  since …"), trust, token and the like, with purpose, warnings, notices and a line of help; the form of an own
  connection or source, or the override of an included source, folds out under its row ("Edit"; an inherited or
  default value shows grey in the field), the forms that add one ("Add Wiki source" etc.) under the list. A token is
  set as "Local token" (pasted; stored as a file in `secrets/`, taken over at once) or "From an environment variable
  (server)" (the variable's name; for `thalamus serve`, read only at the start). The forms of `[semantic]` and
  `[search_all]` fold out in their cards on the tab "Search & server" (the help names the HTTP APIs the endpoints must
  speak); `[server]` is only shown: change it by hand in the file.
- **Check** (a button on Sources for each active source and for `[semantic]`): runs the source's smoke test (as
  `thalamus smoke`) or one embedding and one rerank of a fixed probe text, in the running app; a panel at the top of
  the page shows the result and the log lines of the check. A check sends only fixed probe texts, nothing of a user,
  so the panel shows foreign error texts (an upstream's answer) in full even with `[server] log_queries` off, and
  these lines reach the app log unshortened as well.
- **Access**: the tokens; under them, per client (Claude Code, Claude Desktop, Hermes Agent, another client),
  "Connect …" folds out the form that makes one (see "Connecting clients"). Deleting a token revokes it from the next
  request on.
- **Users & groups**: two tabs, the users (a table with a filter by name, email or group) and the groups, each with
  what it reads in effect; "Edit" opens an entry's own page with its form (`/users/user/<name>`,
  `/users/group/<name>`; see "Rights"). Deleting goes through a page that says what it costs first: a user's tokens,
  whose agents lose access at once, or per member of a group the rights it loses.
- **Log**: how Thalamus is doing. Tiles: the sources by state (with "not reachable since …") and the last reload, the
  problems of the last 24 hours, the calls today and yesterday; the problems of the last 24 hours bundled (failed
  calls and the app log's warnings and errors); the amount of calls of the last 7 days by day, tool and source. Only
  with `[server] log_queries` a banner says "Queries are logged" and a list shows the latest calls: who called which
  tool with which arguments, outcome, items, duration; never results (see "Call log" under Operations notes).
- **Spine** (only while the config includes a `spine.toml`): opens the running Spine app in a new tab, through
  `spine-app --url --config <spine.toml>` (a Spine version with `--url` is needed); if Spine is not installed or not
  running, a page says so.

A new instance has no sources: add a connection and a source on Sources (or `--include` Spine's file), then connect
a client on Access.

"Quit" in the sidebar stops Thalamus, the pages and `/mcp`. The browser opens a start URL with a key; a tab without
it shows "Locked": run `thalamus app` again.

A taken port stops the start with exit 2 (`port 8700 is taken; change [server] port in …`). There is no fallback
port: the clients know this one. All exit codes: see "Exit codes".

Spine's card starts Thalamus with `thalamus app --include <spine.toml> --no-browser`, opens the output of
`thalamus app --url` in a tab (exit 0 means running) and stops it with `thalamus app --quit`. Spine never reads or
writes `thalamus.toml`.

What Spine and [Dr.Thimble](https://git.example.com/tcgoellnitz/drthimble) (the package that installs Spine and
Thalamus together) rely on, so a change here needs a change there: the project and command name `thalamus`;
`thalamus app` with `--include`, `--no-browser`, `--url` (exit 0 and the URL when the app runs, 1 when not) and
`--quit`; the instance folder above, which the installers name; and both tools in the same uv tool bin folder: a start
from the bundle or the Start menu has no PATH with that folder, so Spine finds `thalamus`, and Thalamus finds
`spine-app`, next to its own program first. Dr.Thimble's README lists its whole contract in "The contract with Spine
and Thalamus".

## Quick start: thalamus serve

```bash
uv sync
cp config.example.toml thalamus.local.toml    # git-ignored (*.local.toml)
uv run thalamus token new laptop
```

`token new` prints the token once, then the block for the config:

```text
token for laptop (shown once, hand it to the client):
  <token>

add to the config:
  [clients.laptop]
  token_sha256 = "<hash>"
  read = []
```

The example is the container's and does not start unchanged. In `thalamus.local.toml`:

- `[server]`: `host = "127.0.0.1"`.
- Connections: replace each `token_file = "/run/secrets/…"` with a variable: `token_env = "FACTS_WIKI_TOKEN"` in
  `[wikis.facts]` (a Forgejo token with `read:repository`, `write:repository` with a write `mode`), whose `web_url` you
  point at your own repository, `token_env = "HINDSIGHT_TOKEN"` in `[hindsight.mini]`, whose `url` you
  set to your Hindsight server (its base address), and `rerank_token_env = "RERANK_TOKEN"` in `[semantic]`. If you keep
  LightRAG, set `url` in `[lightrag.books]` to its local address (e.g. `http://127.0.0.1:20005`) and
  `token_env = "LIGHTRAG_TOKEN"`.
- Delete what you do not run: `[sources.stories]` and `[lightrag.books]` without LightRAG; `[semantic]` and
  `[search_all]` without embedding and rerank servers (`[search_all]` needs `[semantic]`). A right that names a
  deleted source is only a warning.
- Replace the example `[clients.*]` with the printed block and fill its `read`, e.g. `read = ["@all"]`.

```bash
export THALAMUS_CONFIG=thalamus.local.toml FACTS_WIKI_TOKEN=<forgejo token> HINDSIGHT_TOKEN=<hindsight token> RERANK_TOKEN=<reranker api key>
export LIGHTRAG_TOKEN=<lightrag api key>    # only if you keep LightRAG
uv run thalamus smoke    # one test query per source
uv run thalamus serve    # /mcp on 127.0.0.1:8000
```

### Development

```bash
uv sync
uv run pytest
```

## Configuration

One TOML file: **connections** say where data lives, **sources** what Thalamus offers from it. The own file is
strict: an unknown section or key is an error. `config.example.toml` explains every key; in short:

```toml
include = ["~/Library/Application Support/spine/spine.toml"]

[server]
port = 8700

[wikis.facts]
web_url = "https://git.example.com/tcgoellnitz/facts"
forge = "forgejo"
token_env = "FACTS_WIKI_TOKEN"

[hindsight.mini]
url = "http://hindsight:8888"
token_file = "secrets/hindsight-token"

[sources.facts_wiki]
wiki = "facts"
trust = "curated"
purpose = """Authoritative, human-curated current facts: …"""

[sources.hindsight]
hindsight = "mini"
bank = "knowledge"
purpose = """Long-term memory distilled from all AI chats: …"""

[sources.team_homelab]    # overrides a source derived from the included file
trust = "selected"
```

Connections:

- `[wikis.<name>]`: `web_url` (the repository's page on the forge; the API address, the page links and the clone
  address `<web_url>.git` derive from it, no SSH), `forge` (`forgejo` or `gitlab`),
  `branch` (default `main`), a token (optional for a public repository), `description` (optional).
- `[hindsight.<name>]`: `url` (the server; each source's MCP address `<url>/mcp/<bank>/` is derived), a token
  (optional).
- `[lightrag.<name>]`: `url` (the API base), a token (optional).

A source `[sources.<name>]` names exactly one connection: `wiki = "<name>"`, `hindsight = "<name>"` with `bank`, or
`lightrag = "<name>"` with an optional `workspace`. `purpose` is the hand-curated routing text agents read; unset,
the kind's default applies (a wiki's depends on its trust: curated facts, or else unreviewed notes). `trust` defaults to `curated` for a wiki, `conversational` for Hindsight, `selected` for LightRAG. A source's
own token replaces its connection's; `enabled = false` switches it off. The other keys depend on the kind
(`pull_ttl`, `mode`, `explore`, `timeout`, …). A source whose connection is missing is skipped with a warning.

- Names of connections, sources and clients: `[a-z][a-z0-9_]{0,39}`. A source's name prefixes its tools.
- Secrets never go into the file: a token is `token_file` or `token_env` (`embed_token_*` and `rerank_token_*` in
  `[semantic]`), and a URL with credentials is refused. A relative `token_file` counts from the directory of the
  file it stands in.
- A write `mode` (`pr_only`, `direct_write`) exists only for own wiki sources, see "Wiki write tools". A wiki whose
  `wiki-schema.toml` says `managed_by = "spine"` (a pipeline wiki) is never written.

`include` lists other files (Spine's `spine.toml`); `~` and paths relative to the own file work. From an included
file Thalamus reads only `[wikis.*]`, `[hindsight.*]` and the `hindsight` + `bank` pairs of `[sinks.*]`; everything
else, unknown keys inside these blocks too, is passed over, and its own `include` as well.

- Each included wiki and each Hindsight bank becomes a source: named like the wiki, or like the first sink naming
  the bank; trust `conversational`, read only, the connection's token, a purpose from a template.
- A block with an invalid value drops alone, with a warning. Keys Thalamus does not read are passed over.
- An own connection or source of the same name wins, with a warning. An own source may use an included connection
  (a second bank on Spine's Hindsight server).
- A `[sources.<name>]` without a connection key overrides a derived source. It may set only `trust`, `purpose`,
  `enabled` and its token; other keys are an error. One that names no derived source is a warning.
- A missing or broken included file is a warning, never an error.

## Rights

One form for a group, a user and a client (`[clients.<name>]` under `serve`):

- `read`: source names, or `@all` (every source, also those to come).
- `max_trust` (optional): hides the sources of this `read` below that trust; `"conversational"` is trust 1 to 3.
  It limits only the `read` beside it.
- `write`: source names only (no `@all`). Writing includes reading, and `max_trust` does not limit it. It works
  only on own wikis with a write `mode`.

A user has the union of its groups' rights and its own; each of its tokens has exactly these. A client under
`serve` is a user with one token and no groups. A name that matches no source (a typo, a source gone), or no
writable one in `write`, is a warning, never an error: the right works again once the source is back.

A client sees only the tools of its sources, and the server instructions list only those. With `[search_all]`,
everyone who may read at least one source gets `memory_search_all` over exactly those; a token with `wait` gets
`fetch_result`. Under `app`, a change on Users & groups takes effect with the next request.

## Live changes

Every 2 s Thalamus compares the modification time, size, inode and change time of its own file, of every included
file and of every token file a source reads; on a change it builds a new state. A save on the page Sources builds it
at once. This holds in both modes, under `serve` for `[clients.*]` too.

- Unchanged sources carry over as they are: no restart, no new clone, no new index; a change of `[semantic]` counts
  as a change of every source.
- Changed and removed sources drain first. A new call on one gets `<name> is being reconfigured; try again in a
  moment`; running calls and jobs end normally, or are cancelled after their tools' time limit. Then the new ones
  start.
- An own file that is broken at the start stops the start. A file that breaks later (own or included, also half
  written) keeps the last good state, with a warning.
- A removed source becomes a notice (`team_homelab removed (…/spine.toml), granted to hermes`) on the page Sources
  and in the log.
- New content in a token file (same path, also a token pasted anew on the page Sources, also a key rotated under
  `/run/secrets`) is picked up within the 2 s round and rebuilds the sources that read it; a token file of
  `[semantic]` counts as a change of `[semantic]`. Write a token file by temp file and rename: a file written in place
  may be read half written in one round, and the next round takes the finished file. In a container, mount the
  secrets folder, not single files: a single-file bind mount pins the old inode, so a rotation by rename stays
  invisible inside.
- Exceptions: `[server]` takes effect at the next start, except `log_queries`, which takes effect at once; a token
  from an environment variable (`*_env`) at the next start as well.

## Connecting clients

Under `app`, "Connect …" for the client on the page Access makes a token for a user and shows it once, with
the snippet that connects the client; Thalamus keeps only its hash. The snippets, with
port and token filled in:

Claude Code (a call may take up to 10 minutes):

```bash
claude mcp add-json thalamus '{"type":"http","url":"http://127.0.0.1:<port>/mcp","headers":{"Authorization":"Bearer <token>"},"timeout":600000}'
```

Claude Code on Windows (PowerShell), without a time limit: Claude Code's default applies, so a long call may end
early.

```powershell
claude mcp add --transport http thalamus http://127.0.0.1:<port>/mcp --header "Authorization: Bearer <token>"
```

Claude Desktop: a block for `claude_desktop_config.json` (macOS `~/Library/Application Support/Claude/`, Windows
`%APPDATA%\Claude\`, elsewhere `~/.config/Claude/`), into its `mcpServers` if it has one. Quit Claude Desktop first
(⌘Q): it writes the file anew when it quits. Needs Node.js (`npx` fetches `mcp-remote`). The token's `wait`
defaults to `40s`: Claude Desktop gives up on a call after 60 s, so a slower one returns a job ticket.

```json
{
  "mcpServers": {
    "thalamus": {
      "command": "npx",
      "args": [
        "mcp-remote",
        "http://127.0.0.1:<port>/mcp",
        "--allow-http",
        "--header",
        "Authorization:${THALAMUS_AUTH}"
      ],
      "env": {
        "THALAMUS_AUTH": "Bearer <token>"
      }
    }
  }
}
```

Hermes Agent: a block for `~/.hermes/config.yaml` (into its `mcp_servers` if it has one) and a line for
`~/.hermes/.env` that holds the token (`MCP_<SERVER NAME>_API_KEY`); `/reload-mcp` in a running session loads it. Hermes
waits 300 s per call, so the token has no `wait`. In a container, Hermes needs the address under which it reaches
Thalamus instead of `127.0.0.1`.

```yaml
mcp_servers:
  thalamus:
    url: http://127.0.0.1:<port>/mcp
    headers:
      Authorization: Bearer ${MCP_THALAMUS_API_KEY}
    timeout: 300
    connect_timeout: 30
    enabled: true
```

Other client: URL `http://127.0.0.1:<port>/mcp` (streamable HTTP) and the header `Authorization: Bearer <token>`.

Under `serve`, use the same snippets by hand with the token from `thalamus token new` (port `8000` by default); give
a Claude Desktop client `wait = "40s"`. Read the token into a variable first, so it stays out of the shell history:

```bash
printf 'Token: '; read -rs THALAMUS_TOKEN; echo
claude mcp add-json thalamus "{\"type\":\"http\",\"url\":\"http://127.0.0.1:8000/mcp\",\"headers\":{\"Authorization\":\"Bearer $THALAMUS_TOKEN\"},\"timeout\":600000}"
```

Hermes takes the block above with the address it reaches Thalamus under; its timeout of 300 s covers explore's
worst case of 150 s.

Clients name the tools after the server: `mcp__thalamus__facts_wiki_search` (`[server] name`, default `thalamus`).
More on slow tools in "Clients and slow tools".

## Windows

Built, not yet tried there; the tests run on macOS only. Prerequisite: Git for Windows (`git` on `PATH`).
`uv tool install .` in a checkout fetches Python 3.14 itself and installs `thalamus`. Built for Windows: the instance
folder `%LOCALAPPDATA%\thalamus` (not the roaming `%APPDATA%`, which may lie on a network share, where SQLite's WAL
mode fails), the instance lock with `msvcrt`, live changes by the same time-and-size check, and a PowerShell
command for Claude Code on the page Access: `claude mcp add --transport http … --header`, without the 10-minute
time limit (JSON inside a PowerShell argument may lose its quotes). Every git call gets `-c core.longpaths=true`
(Thalamus ignores git's system config, where Git for Windows sets it), a git call that times out ends with its
helpers through `taskkill /T /F`, and a clone that is replaced goes away despite git's read-only object files.

## Commands

| Command | Purpose |
|---|---|
| `thalamus app` | run the local app: its pages and `/mcp` on `127.0.0.1` (see "Quick start: thalamus app") |
| `thalamus serve` | run the MCP server (`/mcp`, Streamable HTTP) |
| `thalamus smoke` | one test query per source; exit 0 ok, 1 failure, 2 warnings |
| `thalamus token new <client>` | create a client token (shown once) and its hash; for `serve` (under `app` tokens come from the page Access) |
| `thalamus upstream diff <source>` | drift report against the contract lock (exit 2 if an update is due) |
| `thalamus upstream accept <source>` | write the lock: server version and the upstream tools the facade uses (dev only) |
| `thalamus validate <repo> [--changed-since SHA] [--format md\|json]` | check a wiki clone against its `wiki-schema.toml` (no config needed) |

### Exit codes

| Command | 0 | 1 | 2 |
|---|---|---|---|
| `thalamus app` | the app has quit, handed over to a running app, after `--quit` and `--url` | only `--url` when no app of the instance runs | start errors: instance cannot be opened, config error, port taken, another start holds the lock and does not answer within 20 s, `--quit` does not see the app end within 15 s |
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

## Clients and slow tools

`hindsight_explore` and `hindsight_reflect` can take minutes (`explore` up to 150 s with the defaults), a LightRAG
source's `<name>_ask` about 40 s. How each client copes (its snippet is under "Connecting clients"):

- **Claude Desktop** (and bridges via `npx mcp-remote`) cancels every request after 60 s. Give it a token of its own
  with `wait`: under `app` "Connect Claude Desktop" on the page Access sets `wait` to 40 s; under `serve` its
  `[clients.<name>]` gets `wait = "40s"` (`desktop` in `config.example.toml`). A call still running after `wait`
  returns a job ticket instead (`Job k7m2qx: hindsight_reflect is still running …`). The job keeps running in
  Thalamus; the model fetches the result with `fetch_result(job=…)`, or you ask later for "result k7m2qx".
  `fetch_result()` without a code lists the token's jobs. Only a token with `wait` sees `fetch_result`, and only its
  own jobs.
- **Claude Code** and **Hermes** need no `wait`: their snippets set a long per-server timeout (the Windows command
  sets none, so a long call may end early there; see "Connecting clients").

Job limits in `[server]` (defaults): `job_ttl = "1h"` (a finished result stays fetchable this long),
`max_running_jobs = 3` (calls running at once per token with `wait`, including those still inside `wait`; further
calls fail with "too many running jobs" until one has ended), `max_jobs = 20` (per token; the oldest finished job is
dropped). Under `serve` a client has one token, so the limits count per client. Jobs live only in memory: a restart
cancels running jobs and forgets results. Design: `docs/superpowers/specs/2026-10-06-slow-tool-tickets-design.md`.

## Searching all sources

With `[search_all]` (it needs `[semantic]`) everyone who may read at least one source gets `memory_search_all` (see
"Rights"). It asks every source the caller may read (its `read` within its `max_trust`, plus its `write`) in parallel,
reranks all hits together with the `[semantic]` reranker and shows each hit's best-matching window of `rerank_max_chars`
with its source, trust, date and `score`. The call's own `max_trust` (1 to 5, default 4) leaves out external sources
unless it is 5. The `purpose` in `[search_all]` tells agents when to use it: when no source clearly fits a question.
Without one the built-in default says just that (the text in `config.example.toml`); set your own to hand-curate it. The
tools of each source stay the way to follow up. Design: V1 spec §11a.

- What each source contributes: a wiki its hybrid search (10 hits, whole sections), Hindsight `recall` with budget
  `mid` and 2000 tokens, a LightRAG collection its `search` in mode `mix`, so every call also reaches LightRAG's LLM.
- A source that fails or does not answer within `timeout` becomes a warning (`source_failed`, `source_timeout`);
  if the common rerank fails, the hits come in trust order, alternating between sources (`semantic_unavailable`).
- A call takes at most `timeout` + `rerank_timeout` (default 35 s); a token whose `wait` is shorter gets a job ticket.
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

The image runs `thalamus serve` with `THALAMUS_CONFIG=/config/thalamus.toml` and `THALAMUS_DATA_DIR=/data` as uid
10001; its clients are the `[clients.*]` of that file (see "Two modes"). `<version>` is the one in `pyproject.toml`.

```bash
container build -t thalamus:<version> .
container run -d --init --name thalamus \
  --network ai_shared --network ai_internal \
  -p 0.0.0.0:<port>:8000 -m 512M \
  -v thalamus-data:/data \
  -v /path/to/config:/config:ro \
  -v /path/to/secrets:/run/secrets:ro \
  thalamus:<version>
```

- **`--init`.** `thalamus serve` runs git subprocesses; an init process reaps them (PID 1 would not).
- **Mounted files.** `/path/to/config/thalamus.toml` (a copy of `config.example.toml` with real hashes and `url`s; it
  keeps `[server] host = "0.0.0.0"` and `port = 8000`), `/path/to/secrets/hindsight_token` (the Hindsight API key),
  `/path/to/secrets/facts_wiki_token` (Forgejo token: `read:repository`, `write:repository` with a write `mode`),
  `/path/to/secrets/reranker_token` (llama-server API key) and `/path/to/secrets/lightrag_token` (LightRAG API key,
  only with a LightRAG source). All must be readable by uid 10001 (`thalamus`, the user the image runs as); secrets
  must be printable ASCII (no BOM, no line break inside). Alternative to the secrets mount: pass a token with
  `-e HINDSIGHT_TOKEN=…` and use `token_env = "HINDSIGHT_TOKEN"` instead of `token_file` (likewise for the wiki, the
  reranker and LightRAG).
- **Data volume.** A fresh named volume may be root-owned. If `thalamus serve` reports "cannot create the call log
  directory", fix it once:
  `container run --rm -u 0 --entrypoint chown -v thalamus-data:/data thalamus:<version> 10001 /data`
- **After start:** `container logs thalamus`, then
  `container exec thalamus env THALAMUS_DATA_DIR=/tmp/thalamus-smoke thalamus smoke`. With its own data directory the
  smoke clones the wikis afresh into the container's `/tmp` and leaves the server's mirrors alone (see "Wiki check"
  under Operations notes). `container exec thalamus ps` shows the init process as PID 1, `thalamus` as PID 2.
- **Networks.** The first network (`ai_shared`) carries the published port and egress; Hindsight and LightRAG are
  reached by container name via `ai_internal`. If a host process or a web UI on the host needs their ports, publish
  them on `127.0.0.1` only; Thalamus never uses those host ports (from inside a container a port bound to the host's
  `127.0.0.1` is not reachable).

> **DNS fallback.** Bare hostnames may not resolve across custom networks (apple/container#1809).
> If `thalamus smoke` cannot reach `hindsight`, take the container's IP from `container inspect hindsight`
> and put it into the `url` of the `[hindsight.*]` connection (`http://<ip>:8888`).

**Local test with Docker.** The same image and mounts; a fresh named volume takes the owner of `/data`
from the image, so the `chown` above is not needed. Without the custom networks every `url` in the config
must be reachable from the container (a LAN address instead of `hindsight`).

```bash
docker build -t thalamus:dev .
docker run -d --init --name thalamus \
  -p 127.0.0.1:8000:8000 -m 512m \
  -v thalamus-data:/data \
  -v /path/to/config:/config:ro \
  -v /path/to/secrets:/run/secrets:ro \
  thalamus:dev
docker exec thalamus env THALAMUS_DATA_DIR=/tmp/thalamus-smoke thalamus smoke
```

## Hardening checklist

Do the items of every source you use, then Hermes, Clients, Rotation and Verify.

**Hindsight**
- [ ] Container only in `ai_internal`; no LAN port. If a host process (e.g. the pipeline) needs
      access: `-p 127.0.0.1:30007:8888`. Its web UI, if used, on `127.0.0.1` as well.
- [ ] `HINDSIGHT_API_MCP_ENABLED_TOOLS` limited to read tools; Thalamus needs `recall`, `reflect`, `get_page_tree`,
      `search_pages` and `get_page` (Hindsight 1.2.1 or later; the exact upstream tool definitions are pinned in
      `contract.lock.json`).
- [ ] Rotate the API key, then put the new key in Thalamus's token file (taken over live; restart only if it comes
      from an environment variable); the new key goes only to Thalamus and the pipeline (and to the web UI's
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
      the wiki repos only (read; write only on wikis with a write `mode`). Forgejo tokens are limited by
      category (`read:repository`, `write:repository`), not by repository: the bot's collaborator
      rights draw the line. One token per wiki connection (a source may set its own); one bot per wiki if wikis
      must stay apart. A token of your own account reads all your private repos: replace it.
- [ ] Every wiki with a write `mode` has a valid `wiki-schema.toml` and `thalamus validate` reports no errors
      on it (see "Wiki write tools").
- [ ] `main` of the facts wiki (`pr_only`) protected by a branch protection rule: push disabled for the
      bot, required approvals ≥ 1 (without such a rule the bot, as a collaborator with write access,
      could merge its own pull requests); later the validator as status check.
- [ ] `main` of the agent wiki (`direct_write`): push allowed for the bot, no force push, no deletion.
- [ ] `thalamus smoke` on a wiki with a write `mode` and `forge = "forgejo"`: a bot user without write permission on
      the repository (the API's `permissions.push`, not branch protection) → error, with admin rights → warning. It
      sees the user's rights, not the token's scope: a token without `write:repository` shows only on the first
      push ("… (write permission or branch protection?)").

**Hermes**
- [ ] In `ai_shared`, with a Thalamus token of its own (under `serve` its own `[clients.<name>]`) and a right on
      each source it may use, e.g. `read = ["hindsight", "facts_wiki"]`; every LightRAG collection is a source of
      its own. Routing hints belong in the sources' `purpose` fields.
- [ ] Hermes uses `http://<Thalamus container IP in ai_shared or host LAN IP>:<port>/mcp` (see "Connecting
      clients").

**Clients**
- [ ] Claude Desktop and phone: the Thalamus URL with tokens of their own. Claude Desktop gets its own token with
      `wait`, separate from Claude Code (see "Clients and slow tools").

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
      under Operations notes). Turning it off later leaves the lines written so far as they are.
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
  for a slow reranker; with a faster reranker lower the values. How clients cope: see "Clients and slow tools".
- **Switching the reranker.** The defaults leave room for a slower reranker such as a local llama-server and fit a
  fast one (e.g. vLLM behind LiteLLM) too (`[semantic]` `rerank_candidates`/`rerank_max_chars`, `[search_all]`
  `timeout`/`rerank_timeout`/`rerank_texts`, Hindsight's `timeout`), so switching between them needs no tuning: in
  `[semantic]` change `rerank_url`, the key (`rerank_token_file`/`rerank_token_env`) and `rerank_model` (LiteLLM/vLLM
  needs it, llama-server does not), then save; a change of `[semantic]` rebuilds every source (see "Live changes").
  `source_min_score` depends on the reranker's scale (vLLM/LiteLLM 0–1, llama-server raw values down into the
  negative): remove it on a switch, or set it anew from the `score`s of a few `memory_search_all` results; the wiki
  search only uses the order. Hindsight and LightRAG rerank through their own configs, usually with the same service:
  switch them along, and leave the Hindsight `timeout` of Thalamus at 60 s as long as you may switch back. Tuning for
  the fast one (a larger `rerank_max_chars`) needs a larger `-ub`/`-b` on llama-server before switching back
  (`src/thalamus/sources/wiki/README.md`); for a CPU reranker see "Searching all sources".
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
  `[clients.<client>]`; revoke by deleting the block. Both take effect when the file is saved (see "Live changes").
  Under `app`: make a new token on the page Access and delete the old one there; a deleted token is refused from the
  next request on.
- **Upstream tokens.** New content in the same token file is picked up within 2 s (see "Live changes"); a token from
  an environment variable at the next start.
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
- **Config and data directory.** Where each mode finds its file and its data: see "Two modes".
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

## Wiki format v2

Wiki pages start with YAML front matter (`type`, `updated`, optional `status: draft` and `tags`).
The wiki's own `wiki-schema.toml` defines page types per folder, required sections, expected fact
keys and the review age (V1 spec §10). `thalamus validate <repo>` checks a clone against it (working tree):
Markdown report by default, `--format json` for programs. `--changed-since <sha>` checks only the
pages that differ between `<sha>` and `HEAD` plus the pages linking to them (all pages if
`wiki-schema.toml` changed); it needs a git clone and ignores uncommitted edits. For a PR branch pass
the merge base. Search, read and list do not judge pages by `wiki-schema.toml`: results carry `updated`,
drafts come back as `unverified`, and the wiki's `purpose` tells agents how old is too old. The wiki check
(see "Operations notes") validates the whole wiki in the background; `<wiki>_check` lists its findings.
With a write `mode` the write tools load `wiki-schema.toml` from the repository (its `ignore` and the validator)
and refuse every write without a valid one (see "Wiki write tools").

## Wiki write tools

Off by default. A wiki gets write tools only with `mode` in its own source section **and** only for those who have
the source in `write` (see "Rights"; V1 spec §9.6). A write `mode` needs a token (`token_env` or `token_file` of the
source or its connection: one token with `write:repository` for reads and writes). Without one the own file is in
error: a start stops, a later save keeps the last good state (see "Live changes").

- `mode = "pr_only"` → `<wiki>_propose(title, changes, description, base)`: one commit on a new branch
  `thalamus/<user>/<date>-<slug>-<hex>` (under `serve` the user is the client), then a pull request on the forge of
  the wiki's connection, which must be `forge = "forgejo"` (otherwise the own file is in error, as above). Nothing
  changes on `main` until you merge.
- `mode = "direct_write"` → `<wiki>_write(message, changes, base)`: one commit pushed to the branch of an agent wiki;
  needs `trust = "unverified"` (or `external`). The forge is used only by `thalamus smoke` here, to check the bot's
  rights on Forgejo.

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

Writes go through `wikis/<name>.write` in the data directory, a clone of its own (never the read mirror), one at a
time per wiki; when that clone sees a newer commit than the read mirror, the next read pulls. A client that gives up
does not stop a write: it finishes, and its outcome shows only in the server log (`container logs thalamus`; under
`app` `logs/thalamus.log` of the instance; without `[server] log_queries` only the commit SHA and the error class), not in the call log.
If opening the pull request fails after the push, the branch stays and the error names it: open the pull request by
hand (Thalamus never deletes branches). Like the mirror, a write killed by a server stop can leave a git lock file in
`<name>.write/.git/` (e.g. `index.lock`): remove it by hand if writes keep failing with "cannot update the write
clone".

## Upgrading an upstream deliberately

`thalamus upstream diff <source>` → adapt the adapter → tests → `thalamus upstream accept <source>` → commit.
Run it where the upstream is reachable: LightRAG via its `url`; Hindsight, after hardening, only on its own host
through `-p 127.0.0.1:30007:8888`. There (on the Mini) run `thalamus smoke`, `thalamus upstream diff/accept` and the
local tests with `url = "http://127.0.0.1:30007"` in the `[hindsight.*]` connection (or from the laptop through an
SSH tunnel to that port, untested). Details: `src/thalamus/sources/hindsight/README.md` and
`src/thalamus/sources/lightrag/README.md`. Adding a source: `docs/extending.md`.
