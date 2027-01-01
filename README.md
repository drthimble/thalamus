# <img src="src/thalamus/interfaces/web/static/thalamus-day.svg" alt="" width="72" align="absmiddle"> Thalamus

**One long-term memory for all your AI agents.** Thalamus is a self-hosted MCP server that puts Hindsight memory
banks, git wikis (Forgejo, GitLab or GitHub) and LightRAG collections behind one endpoint. Claude Desktop, Claude
Code, Hermes and other MCP clients each get their own token and see only the sources you allow. Every result says
where it comes from and how far to trust it.

The endpoint is `/mcp`, and only Thalamus holds the upstream tokens. A result carries its source and a trust level
(a wiki page by its author: a person, Spine or an agent), and agents get tools per source (`facts_wiki_search`, `hindsight_recall`, …) plus one search across all of them.

Thalamus runs as a local app with an overview and pages for sources, access, users and the log (`thal app`), or
headless as a server, also in a container (`thal serve`).

[![A tour of Thalamus' app: the sources with their trust levels, a user's rights, and a token that connects Claude Code](docs/images/thalamus-tour.gif)](docs/thalamus-tour.md)

Too fast? [The same tour, step by step](docs/thalamus-tour.md).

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
  commit (`read` with `at`) and `check` it against the wiki's schema; in a wiki that allows it
  an agent with write access writes pages of its own, never a person's or Spine's.
- **For a team too.** A wiki or bank that several people fill is a source like any other: you say
  which agents and users may read it, every page names its author, and your private sources stay with those
  you allow ([how a team shares](https://github.com/drthimble/spine/blob/main/docs/wiki-sharing.md#a-shared-wiki)).

## Spine, Thalamus, Colliculus and Dr.Thimble

[Spine](https://github.com/drthimble/spine) collects your chats with AI tools and writes them
into Hindsight banks and git wikis; [Thalamus](https://github.com/drthimble/thalamus) is the MCP
server that lets your agents read them, with a token and rights per agent;
[Colliculus](https://github.com/drthimble/colliculus) finds the questions in them that are worth
talking about, and your agent asks you; [Dr.Thimble](https://github.com/drthimble/drthimble)
installs all three together. Spine and Thalamus run on their own as well: Spine without Thalamus,
Thalamus alone (also in a container), Spine's core as a CLI without the app. Which wikis and banks
to set up:
[a recommended memory setup](https://github.com/drthimble/drthimble#a-recommended-memory-setup).

Thalamus reads the same connection blocks as Spine (`[wikis.*]`, `[hindsight.*]`): `include`
Spine's `spine.toml`, and each of its wikis and banks becomes a source. Agents may write agent
pages in a wiki that allows it (every wiki names its maintainer in `_meta/wiki.toml`); Spine's
topic pages rank their sources person > chat > agent and list where they disagree. Spine can
start and stop Thalamus.

## What you need besides

These are programs of their own and not included. You run them yourself or use a hosted one, and
enter the address. Each is optional; with git alone Thalamus serves your wikis.

| | For | Without it |
|---|---|---|
| **[Hindsight](https://github.com/hindsightai/hindsight)**, a memory server | the memory banks | you use the wikis alone |
| **LightRAG** | document collections | you leave that source out |
| **An embedding server and a reranker** | the wiki search by meaning, and `memory_search_all`, one search across all sources | the wiki search matches words only, and `memory_search_all` is off |

## Install

- **Users:** install [Dr.Thimble](https://github.com/drthimble/drthimble); it brings Thalamus along.
- **From PyPI:** `uv tool install drthimble-thalamus` (PyPI's `thalamus` is another project).
- **From source:** with [uv](https://docs.astral.sh/uv/), pinned to the committed `uv.lock`
  (Python 3.14 or later, git on `PATH`):

  ```bash
  git clone https://github.com/drthimble/thalamus.git
  cd thalamus
  uv sync --locked
  ```

- **Server:** the `Dockerfile` builds an image that runs `thal serve`.

Details: [docs/install.md](docs/install.md).

## Quick start

```bash
uv run thal app    # or just: thal app, when installed
```

The browser opens the app. On **Sources** add a connection and a source (or start once with
`thal app --include <spine.toml>`), on **Access** connect a client: "Connect Claude Code" makes a token and shows
the command that connects it. See [docs/app.md](docs/app.md) and [docs/clients.md](docs/clients.md).

## Commands

| Command | Purpose |
|---|---|
| `thal app` | the local app: its pages and `/mcp` on `127.0.0.1` (`/mcp` on every address with `[server] host = "0.0.0.0"`) |
| `thal serve` | the MCP server alone, its clients in the config file |
| `thal smoke` | one test query per source |
| `thal token new <client>` | a client token for `serve` |
| `thal upstream diff <source>`, `accept` | drift against the upstream contract lock |
| `thal validate <repo>` | check a wiki clone against its `wiki-schema.toml` |

Options and exit codes: [docs/operations.md](docs/operations.md).

## Documentation

- [docs/architecture.md](docs/architecture.md): the two modes, connections and sources, trust, the live state, rights,
  jobs, module map and glossary.
- [docs/install.md](docs/install.md): Dr.Thimble, from source with uv, `thal serve`, the container,
  Windows.
- [docs/configuration.md](docs/configuration.md): the config file and included files; every key is explained in
  [thalamus.toml.example](thalamus.toml.example).
- [docs/app.md](docs/app.md): `thal app`, its instance folder and its pages.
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
uv sync --locked
uv run pytest
uvx ruff check
```

The tests run on Linux and Windows on every push that changes code, and on macOS on the
maintainer's own Mac before every release.

`main` holds the releases, work happens on `develop`. What changed in each release is in
[CHANGELOG.md](CHANGELOG.md).

## About this project

Thalamus, Spine, Colliculus and Dr.Thimble are a private project by Dr. Thimo-Christian Göllnitz.
Most of the code was written by AI coding agents (Claude Code), steered, reviewed and tested by
me; the design documents behind that work are in `docs/superpowers/`, in German.
Support is best effort: issues are welcome, but there are no guarantees on response times, and I
do not take outside contributions for now. To report a security problem, see
[SECURITY.md](SECURITY.md). Licensed under the [Apache License 2.0](LICENSE).

<!-- mcp-name: io.github.drthimble/thalamus -->
