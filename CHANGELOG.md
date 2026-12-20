# Changelog

What changed in each release of Thalamus. A release counts major.feature.bugfix on its own,
apart from Spine's (see [Versions](https://github.com/drthimble/drthimble/blob/main/docs/versions.md)
in Dr.Thimble's docs); each entry says which Spine it works with.

## Unreleased (planned 2.1.0)

Works with Spine 2.1.x: wiki format `base = 2`.

- The wiki format is `base = 2` (`[frontmatter]` and `[kinds.*]` in `wiki-schema.toml`, the
  `author` line of each page). Thalamus reads only `base = 2`: a wiki in `base = 1` is refused
  with a message to bring it to `base = 2`. Spine 2.1 rewrites the wikis it keeps; a wiki kept
  by hand needs its `wiki-schema.toml` changed.

## 2.0.0 (unreleased)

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
