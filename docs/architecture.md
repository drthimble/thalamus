# Architecture

Thalamus is one MCP endpoint (`/mcp`, streamable HTTP) in front of the memory of your agents: Hindsight banks, git
wikis and LightRAG collections. Only Thalamus holds the upstream tokens. A client has a token of its own and sees
only the tools of the sources it may use. Every result is labeled with its source and a trust level.

Design: V2 (modes, configuration, rights, live changes, app)
`docs/superpowers/specs/2026-11-25-v2-oberflaeche-config-design.md`, V1 (tools, results, trust)
`docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md`.

## Two modes

One program and one TOML file, two ways to run them:

| | `thalamus app` | `thalamus serve` |
|---|---|---|
| For | anyone, locally; started by hand or from Spine's card "Companion apps" | headless runs: development, the container |
| Pages | five, in the browser ([the app](app.md)) | none |
| Users and tokens | users, groups and tokens in `thalamus.db` of the instance; `[clients.*]` is passed over unread (the Server card on Sources names them) | `[clients.*]` in the TOML, one token per client; no database |
| Address | `[server] host`: `127.0.0.1` (default) or `0.0.0.0` (`/mcp` from other computers and containers too); the pages answer only on `127.0.0.1` and only to this computer | `[server] host` (default `127.0.0.1`; `0.0.0.0` in the container) |
| Port | `[server] port`: default `8000`, the `thalamus.toml` the app creates sets `8700` | `[server] port`, default `8000` |
| Config | `thalamus.toml` in the instance folder, or `--config PATH` | `--config PATH`, else `$THALAMUS_CONFIG`, else `./thalamus.toml` |
| Data (clones, caches, call log) | `data/` in the instance folder | `$THALAMUS_DATA_DIR`, default `./data` |
| New client token | page Access | `thalamus token new <client>` |

Everything else is the same in both: configuration, `include`, rights, live changes, the MCP side, the call log.
For `serve`, `smoke` and `upstream`, `--config` stands before the command (`thalamus --config x.toml smoke`). For
`app` it follows the command and makes the folder of that file the instance, so `app` and `serve` can share one
file; `$THALAMUS_CONFIG` does not apply to `app`. `token new` and `validate` read no config.

## Connections and sources

A **connection** says where data lives and how Thalamus reaches it: `[wikis.<name>]` (a git repository on Forgejo,
GitLab or GitHub), `[hindsight.<name>]` (a Hindsight server), `[lightrag.<name>]` (a LightRAG server). A **source** says what
Thalamus offers from it: `[sources.<name>]` names exactly one connection, and its name prefixes its tools
(`facts_wiki_search`). The connection key is the source's **kind** (wiki, Hindsight, LightRAG); each kind is one
folder under `src/thalamus/sources/` (see [extending.md](extending.md)).

An **included file** (`include = [...]`, usually Spine's `spine.toml`) brings connections and sources of its own:
each wiki and each Hindsight bank Spine writes becomes a source. Spine writes these wikis and banks (there: sinks);
Thalamus lets agents read them, and write agent pages in a wiki that allows it. Thalamus never writes an included file. Details:
[configuration.md](configuration.md).

## Trust

Every source has a trust level: `curated` (1, checked by a person) > `selected` (2) >
`conversational` (3) > `unverified` (4) > `external` (5, from the web). A result of a bank or a collection carries
its source's trust. A result of a wiki carries none of its own: each
wiki page in it carries its trust by its `author` (a person's page the wiki's trust, a
chat file `conversational`, a topic page by Spine and an agent page `unverified`), and a page marked `status: draft` comes back `unverified`.
For a wiki the configured trust is therefore only a cap (see "Wiki pages and trust" in [tools.md](tools.md)). A source's `purpose` is the hand-curated routing text
agents read: it heads every tool description of the source and is its line in the server instructions.

## The live state

The loaded config with its built and started sources is the **live state** (`core/live.py`). It never changes in
place: a change makes a new one.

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

## Rights

One form for a group, a user and a client (`[clients.<name>]` under `serve`):

- `read`: source names, or `@all` (every source, also those to come).
- `max_trust` (optional): hides the sources of this `read` below that trust, and in a wiki the pages below it;
  `"conversational"` is trust 1 to 3.
  It limits only the `read` beside it.
- `write`: source names only (no `@all`). Writing includes reading, and `max_trust` does not limit it. It works
  only on wikis with a token (`<wiki>_write`), and only where the wiki's `_meta/wiki.toml` has a valid maintainer and sets `agents = true`.

A user has the union of its groups' rights and its own; each of its tokens has exactly these. A client under
`serve` is a user with one token and no groups. A name that matches no source (a typo, a source gone), or no
writable one in `write`, is a warning, never an error: the right works again once the source is back.

A client sees only the tools of its sources, and the server instructions list only those, followed by a suggested
order over them built from trust, kind and their read tools (`core/routing.py`, see [tools.md](tools.md)). With `[search_all]`,
everyone who may read at least one source gets `memory_search_all` over exactly those; a token with `wait` gets
`fetch_result`. The same instructions also come as the tool `memory_guide` and the resource `thalamus://guide`, built
per request for clients that drop the handshake's instructions. Under `app`, a change on Users & groups takes effect with the next request. Tokens are stored as
SHA-256 hashes only.

## Jobs

Some tools take minutes (`hindsight_explore`, `hindsight_reflect`, a LightRAG `<name>_ask`), longer than some clients
wait. A token with `wait` gets a job ticket instead of a timeout when a call runs longer than that: the call keeps
running in Thalamus, and `fetch_result(job=…)` fetches its result later. Jobs live only in memory: a restart cancels
running jobs and forgets results. Which client needs `wait`, and the limits: [clients.md](clients.md).

## Module map

| Folder | What |
|---|---|
| `src/thalamus/cli.py` | the command `thalamus` and its subcommands |
| `src/thalamus/core/` | config (`config.py`, `connections.py`, `include.py`, `resolve.py`), the live state (`live.py`, `guard.py`), rights and tokens (`access.py`, `userdb.py`), the result envelope, the call log, drift checks, `memory_search_all` |
| `src/thalamus/sources/<kind>/` | one folder per kind: `wiki`, `hindsight`, `lightrag`, each with a README |
| `src/thalamus/interfaces/mcp/` | the MCP side (FastMCP): tools, rights and instructions per request, time limits, jobs |
| `src/thalamus/interfaces/web/` | the pages of `thalamus app` (Starlette, Jinja, htmx), with the catalogs `i18n/en.toml` and `i18n/de.toml` |
| `src/thalamus/app/` | the start of `thalamus app`: the instance folder, its lock, handing over to a running app; `instance.py` and `running.py` are the same files in Spine and Colliculus, `names.py` holds what is Thalamus' own in them |

## Glossary

- **Connection**: a `[wikis.*]`, `[hindsight.*]` or `[lightrag.*]` block: where a service is and its token.
- **Source**: a `[sources.*]` block, or one derived from an included file: what agents get from a connection.
- **Kind**: wiki, Hindsight or LightRAG; the connection key a source names.
- **Included file**: another config whose connections and banks Thalamus reads (Spine's `spine.toml`).
- **Override**: a `[sources.<name>]` without a connection key: it changes trust, purpose, token or `enabled` of a
  source derived from an included file.
- **Instance**: the folder of `thalamus app` with `thalamus.toml`, `thalamus.db`, `secrets/`, `data/` and `logs/`.
- **Live state**: the config and the running sources built from it; a change makes a new one.
- **Trust**: how far agents may trust a source, 1 (`curated`) to 5 (`external`).
- **Job**: a slow call handed out as a ticket to a token with `wait`.
- **Drift**: an upstream tool that changed against the contract lock (`contract.lock.json`).
