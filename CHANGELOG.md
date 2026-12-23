# Changelog

What changed in each release of Thalamus. A release counts major.feature.bugfix on its own,
apart from Spine's (see [Versions](https://github.com/drthimble/drthimble/blob/main/docs/versions.md)
in Dr.Thimble's docs); each entry says which Spine it works with.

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
