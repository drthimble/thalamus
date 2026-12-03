# Configuration

One TOML file: **connections** say where data lives, **sources** what Thalamus offers from it. The key reference is
[`config.example.toml`](../config.example.toml): it explains every key, with its default. Under `thalamus app` the
page Sources edits the file and keeps your comments ([app.md](app.md)); under `thalamus serve` you edit it by hand.
Either way a change takes effect while Thalamus runs ([architecture.md](architecture.md), "The live state").

The own file is strict: an unknown section or key is an error. In short:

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

## Connections

- `[wikis.<name>]`: `web_url` (the repository's page on the forge; the API address, the page links and the clone
  address `<web_url>.git` derive from it, no SSH), `forge` (`forgejo`, `gitlab` or `github`),
  `branch` (default `main`), a token (optional for a public repository), `description` (optional).
- `[hindsight.<name>]`: `url` (the server; each source's MCP address `<url>/mcp/<bank>/` is derived), a token
  (optional).
- `[lightrag.<name>]`: `url` (the API base), a token (optional).

Spine's `spine.toml` uses the same `[wikis.*]` and `[hindsight.*]` blocks (a shared contract), so one block serves
both programs.

## Sources

A source `[sources.<name>]` names exactly one connection: `wiki = "<name>"`, `hindsight = "<name>"` with `bank`, or
`lightrag = "<name>"` with an optional `workspace`. `purpose` is the hand-curated routing text agents read; unset,
the kind's default applies (a wiki's depends on its trust: curated facts, or else unreviewed notes). `trust`
defaults to `curated` for a wiki, `conversational` for Hindsight, `selected` for LightRAG. A wiki's pages carry their
own trust by `author` (a person's page, or one without `author`, gets the wiki's `trust`; Spine's pages, agent pages
and drafts get less, never more): the wiki's `trust` only caps them. A source's own token replaces its connection's;
`enabled = false` switches it off. The other keys depend on the kind (`pull_ttl`, `ignore`, `explore`, `timeout`,
…): see the example and the README of each kind under
`src/thalamus/sources/`. A source whose connection is missing is skipped with a warning.

- Names of connections, sources and clients: `[a-z][a-z0-9_]{0,39}`. A source's name prefixes its tools.
- Secrets never go into the file: a token is `token_file` or `token_env` (`embed_token_*` and `rerank_token_*` in
  `[semantic]`), and a URL with credentials is refused. A relative `token_file` counts from the directory of the
  file it stands in.
- A wiki source with a token gets `<wiki>_write`; agents write with it only agent pages, and only in a wiki whose
  `_meta/wiki.toml` has a valid maintainer and sets `agents = true` (the wiki decides, not the config): see "Wiki write tools" in
  [tools.md](tools.md).

## Included files

`include` lists other files (Spine's `spine.toml`); `~` and paths relative to the own file work. From an included
file Thalamus reads only `[wikis.*]`, `[hindsight.*]` and the `hindsight` + `bank` pairs of `[sinks.*]`; everything
else, unknown keys inside these blocks too, is passed over, and its own `include` as well.

- Each included wiki and each Hindsight bank becomes a source: named like the wiki or the bank (a bank whose name
  breaks the name rule: like the first sink naming it); trust `curated` for a wiki (the cap of its pages, which
  carry their own trust by author) and `conversational` for a bank, the connection's token (a wiki with one gets
  `<wiki>_write`), a purpose from a template.
- A block with an invalid value drops alone, with a warning. Keys Thalamus does not read are passed over.
- An own connection or source of the same name wins, with a warning. An own source may use an included connection
  (a second bank on Spine's Hindsight server).
- A `[sources.<name>]` without a connection key overrides a derived source. It may set only `trust`, `purpose`,
  `enabled` and its token; other keys are an error. One that names no derived source is a warning.
- A missing or broken included file is a warning, never an error.

## Server, search and clients

- `[server]`: `name` (the MCP server name clients see, default `thalamus`), `host`, `port`, `public_host` (the
  address clients reach this computer by, for the snippets of `thalamus app`; unset: `127.0.0.1`), `log_queries` and
  the job limits (`job_ttl`, `max_running_jobs`, `max_jobs`; see [clients.md](clients.md)). It takes effect at the
  next start, except `log_queries` and `public_host`, which take effect at once.
- `[semantic]` (optional): the embedding server and the reranker for the wiki search by meaning and for
  `memory_search_all`. `max_concurrent` counts per endpoint for the whole process (all wikis and
  `memory_search_all` share it); a waiting search goes before the wikis' background embedding.
- `[search_all]` (optional, needs `[semantic]`): the tool `memory_search_all` ([tools.md](tools.md)).
- `[clients.<name>]` (only `thalamus serve`): `token_sha256` from `thalamus token new <client>`, the rights `read`,
  `write`, `max_trust` ([architecture.md](architecture.md), "Rights") and optionally `wait`. Under `thalamus app`
  users, groups and tokens live in the instance's database instead, and `[clients.*]` is passed over.
- `[experimental.<name>]` (optional, needs `unlock = ["experimental"]`): prototypes that may change or be
  removed ([experimental/README.md](experimental/README.md)).
