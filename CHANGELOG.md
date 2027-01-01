# Changelog

What changed in each release of Thalamus. A release counts major.feature.bugfix on its own,
apart from Spine's (see [Versions](https://github.com/drthimble/drthimble/blob/main/docs/versions.md)
in Dr.Thimble's docs); each entry says which Spine it works with.

## Unreleased

- Every MCP tool says whether it only reads or may change and delete (the MCP hints `readOnlyHint`,
  `destructiveHint`, `idempotentHint` and `openWorldHint`), so a client can ask you before `<wiki>_write` and need
  not ask before a search.

## 2.1.2 (2027-01-01)

Works with Spine 2.1.x to 2.3.x: wiki format `base = 2`.

### Features

- The command is now `thal`, short like `colli`: `thal app`, `thal serve` and so on. `thalamus` still runs, so
  nothing that calls it needs a change.
- `uvx drthimble-thalamus app` starts the app without installing it: the package has a second
  command with its own name, beside `thal`.
- "Connect Hermes Agent" on the page Access shows one command, `hermes mcp add …`, for Hermes Desktop,
  Hermes in the browser and the terminal, instead of a block for `config.yaml` and a line for `.env`.
  A Hermes that is connected already needs no change.
- The sidebar and the card **Companion apps** link to Colliculus while **Start Colliculus with Spine** is on
  in Spine; the card says whether it runs. The links to the other apps stand apart from Thalamus' pages.
- `<name>_recall` and `<name>_explore` say when no memory of a Hindsight bank fits the question (notice `weak_matches`),
  instead of only listing the nearest ones; they still list them. `weak_below` in the source sets the limit, 0
  switches it off. It needs a reranker in Hindsight.
- Thalamus names the versions of Hindsight it supports: 1.3.0 to 1.4.1.
- `thal app --backup-list` names what an update must save of an instance, as JSON: the database, the
  config file and `secrets/`. Spine's one-click update of Dr.Thimble asks for it.

### Fixes

- A new commit in a large wiki no longer stops the whole server while its pages are indexed: only
  calls to that wiki wait.
- The wiki search by meaning copes with a slow embedding server: `[semantic] batch_size` is 8 by default
  (was 32; the reranker gets the same batches), a search uses the sections that are embedded while others
  are still missing, and an embedding that failed starts again by itself instead of with the next search.
- In Safari's dark mode, Thalamus' logo is sharp and Spine's icon in the sidebar is the dark one.
- With `[server] host = "0.0.0.0"` the app's pages refuse a request from another computer also when
  it claims to be sent to `127.0.0.1`. `/mcp` is as before.
- On Windows, a page path an agent names can no longer reach the wiki's `.git` folder by another spelling of
  it, such as `.git.` or `git~1`; such a path is refused on every system.
- FastMCP is 4.2: 4.0 has two reported security holes, in parts Thalamus does not use.
- Saving a new key or a new source puts it above the comment of the next section of `thalamus.toml`, no
  longer below it, and removing a source or connection leaves that comment there.
- `thal app --quit` and `--url` no longer say that Thalamus is not running when it runs and only its
  key `secrets/app.secret` was deleted: they end with exit code 2 and say so. A second start says so
  as well, after three seconds.
- A `thalamus.db` that cannot be written, as in a folder without write permission, is a message at the start
  and no traceback.
- Only your own user account can read what is private in what the app creates: the instance folder, `data/`, `logs/`
  and the database. In an instance folder from before, `secrets/`, `data/`, `logs/` and the database lose
  the rights of others at the next start; a folder you chose with `--config` keeps its own. Nothing
  changes on Windows.
- `docs/installation.md` is called `docs/install.md`.

## 2.1.1 (2026-12-30)

A fix for Hindsight 1.3.2 and later. Works with Spine 2.1.x, as 2.1.0 does.

- The memories of `<name>_recall`, `<name>_explore` and `memory_search_all` show their `context` again
  (the occasion a memory was noted in). Hindsight sends it in another place since 1.3.2, and Thalamus
  left it out without a word. Older versions of Hindsight work as before.
- With Hindsight 1.3.3 and later, results no longer carry the warning `upstream_drift` about
  `search_pages`: Thalamus is now checked against Hindsight 1.4.1.

## 2.1.0 (2026-12-23)

Works with Spine 2.1.x: wiki format `base = 2`.

- The wiki format is `base = 2` (`[frontmatter]` and `[kinds.*]` in `wiki-schema.toml`, the
  `author` line of each page). Thalamus reads only `base = 2`: a wiki in `base = 1` is refused
  with a message to bring it to `base = 2`. Spine 2.1 rewrites the wikis it keeps; a wiki kept
  by hand needs its `wiki-schema.toml` changed.
- Every wiki page carries its own trust, by its `author`: a person's page the wiki's trust, a
  chat file `conversational`, a topic page or an agent page `unverified`. A client's `max_trust`
  hides pages, not whole wikis.
- Agents write pages of their own with `<wiki>_write`, in a wiki whose `_meta/wiki.toml` names a
  maintainer and sets `agents = true`; they cannot change a person's or Spine's page. A wiki from
  Spine's file can be written this way too, if its connection has a token.
- Gone: the key `mode` of a wiki source (now an error), `<wiki>_propose` and its pull requests,
  `managed_by` and the page types of `wiki-schema.toml`.

## 2.0.1 (2026-12-23)

A security fix for Windows. Works with Spine 2.0.x, as 2.0.0 does.

- On Windows, the wiki write tools took a page path with a backslash or a drive (`..\..\x.md`),
  which leads out of the wiki's clone: a client with the right to write to a wiki in `mode`
  `pr_only` or `direct_write` could create, change, move or delete `.md` files outside it. Such paths
  are refused now, on every system. macOS and Linux were not affected, nor were wikis that are only
  read (the default).

## 2.0.0 (2026-12-23)

The first public release. Works with Spine 2.0.x: wiki format `base = 1`, the connection blocks
`[wikis.*]` and `[hindsight.*]` of the `spine.toml` it includes.

The package is called `drthimble-thalamus` (PyPI has another project called `thalamus`); the
command `thalamus` and the import name `thalamus` are the same as before.

- One MCP endpoint (`/mcp`) in front of Hindsight banks, git wikis (Forgejo, GitLab, GitHub) and
  LightRAG collections; each client has a token of its own and sees only its sources.
- A trust level on every source and every result, from `curated` to `external`.
- `memory_search_all` across all sources, and `explore` on a bank.
- Wiki tools with history (`history`, `read` with `at`), `check` against the wiki's schema, and
  changes proposed as pull requests.
- The local app `thalamus app`, and `thalamus serve` for a server or a container.
- A wiki in another format than `base = 1` is refused with a message saying whether Thalamus or
  the wiki is behind.

V1, the tag `v1`, was the version before; 2.0.0 does not read its config.
