# <img src="src/thalamus/interfaces/web/static/thalamus-day.svg" alt="" width="72" align="absmiddle"> Thalamus

One MCP endpoint for the memory of your agents. Thalamus serves `/mcp` in front of Hindsight memory banks, git wikis
(Forgejo, GitLab or GitHub) and LightRAG collections. Only Thalamus holds the upstream tokens: each client gets a token of its
own and sees only the sources it may use. Every result is labeled with its source and a trust level (a wiki page
by its author: a person, Spine or an agent), and agents get tools per source (`facts_wiki_search`, `hindsight_recall`, …) plus one search across all of them.

Thalamus runs as a local app with an overview and pages for sources, access, users and the log (`thalamus app`), or
headless as a server, also in a container (`thalamus serve`).

**With Spine and Dr.Thimble.** [Spine](https://github.com/drthimble/spine) collects your chats
with AI tools and writes them into Hindsight banks and git wikis; Thalamus lets agents read them, and write agent
pages in a wiki that allows it (every wiki names its maintainer in `_meta/wiki.toml`). Spine's topic pages rank
their sources person > chat > agent and list where they disagree. Both read the same
connection blocks (`[wikis.*]`, `[hindsight.*]`): `include` Spine's `spine.toml`, and each of its wikis and banks
becomes a source. Spine can start and stop Thalamus. [Dr.Thimble](https://github.com/drthimble/drthimble)
installs both together.

- **Where it came from.** My agents needed my memories, with rights set clearly: one token per
  agent, each allowed only what it needs, and never the central token of Hindsight or LightRAG in
  an agent's hands.
- **Trust.** Every source has a trust level, from `curated` (checked by a person) through
  `selected`, `conversational` and `unverified` to `external`. Every result carries it, and the
  server's guidance tells agents which source wins when they disagree.
- **Across and deeper.** `memory_search_all` asks every source at once and reranks the hits
  together. A bank's `explore` first lets Hindsight reflect on the question, then follows up with
  recalls of the queries it suggests, to dig further than one search would.
- **Wikis with history.** The wiki tools show a page's `history`, read it as it was at a date or
  commit (`read` with `at`) and `check` it against the wiki's schema; with write access an agent
  proposes changes as pull requests.

`main` holds the releases, work happens on `develop`. V1 is the tag `v1`; V2 does not read its config.

## Install

- **Users:** install [Dr.Thimble](https://github.com/drthimble/drthimble); it brings Thalamus along.
- **Developers:** in a checkout, `uv sync` (Python 3.14 or later, git on `PATH`).
- **Server:** the `Dockerfile` builds an image that runs `thalamus serve`.

Details: [docs/installation.md](docs/installation.md).

## Use

```bash
uv run thalamus app    # or just: thalamus app, when installed
```

The browser opens the app. On **Sources** add a connection and a source (or start once with
`thalamus app --include <spine.toml>`), on **Access** connect a client: "Connect Claude Code" makes a token and shows
the command that connects it. See [docs/app.md](docs/app.md) and [docs/clients.md](docs/clients.md).

| Command | Purpose |
|---|---|
| `thalamus app` | the local app: its pages and `/mcp` on `127.0.0.1` (`/mcp` on every address with `[server] host = "0.0.0.0"`) |
| `thalamus serve` | the MCP server alone, its clients in the config file |
| `thalamus smoke` | one test query per source |
| `thalamus token new <client>` | a client token for `serve` |
| `thalamus upstream diff <source>`, `accept` | drift against the upstream contract lock |
| `thalamus validate <repo>` | check a wiki clone against its `wiki-schema.toml` |

Options and exit codes: [docs/operations.md](docs/operations.md).

## Where to read on

- [docs/architecture.md](docs/architecture.md): the two modes, connections and sources, trust, the live state, rights,
  jobs, module map and glossary.
- [docs/installation.md](docs/installation.md): Dr.Thimble, from source with uv, `thalamus serve`, the container,
  Windows.
- [docs/configuration.md](docs/configuration.md): the config file and included files; every key is explained in
  [config.example.toml](config.example.toml).
- [docs/app.md](docs/app.md): `thalamus app`, its instance folder and its pages.
- [docs/clients.md](docs/clients.md): connecting Claude Code, Claude Desktop, Hermes and other clients; slow tools.
- [docs/tools.md](docs/tools.md): the MCP tools, `memory_search_all`, the wiki format and the wiki write tools.
- [docs/operations.md](docs/operations.md): commands and exit codes, the hardening checklist, logs, operations
  notes, upgrading an upstream.
- [docs/extending.md](docs/extending.md): adding or removing a source kind.
- [docs/experimental/](docs/experimental/README.md): prototypes behind `unlock = ["experimental"]` that may
  change or be removed, such as the System One proxy for a decision model behind Hindsight.
- The source kinds: [wiki](src/thalamus/sources/wiki/README.md), [Hindsight](src/thalamus/sources/hindsight/README.md),
  [LightRAG](src/thalamus/sources/lightrag/README.md).

## Development

```bash
uv sync
uv run pytest
```

## About this project

Thalamus, Spine and Dr.Thimble are a private project by Dr. Thimo-Christian Göllnitz
(tcgoellnitz). Most of the code was written by AI coding agents (Claude Code), steered, reviewed
and tested by me; the design documents behind that work are in `docs/superpowers/`, in German.
Support is best effort: issues are welcome, but there are no guarantees on response times, and I
do not take outside contributions for now. Licensed under the [Apache License 2.0](LICENSE).
