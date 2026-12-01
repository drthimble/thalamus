# Experimental

Prototypes that are not done yet. They may change or be removed in any release without notice, and nothing else in
Thalamus depends on them.

Each one has a section `[experimental.<name>]` in `thalamus.toml` and runs only when the file also unlocks
experimental parts with a top-level key (before the first `[table]`):

```toml
unlock = ["experimental"]

[experimental.systemone_proxy]
# ...
```

Without the unlock a section is ignored, with a warning in the log; a section in error is ignored the same way. Only
an `[experimental]` that is no table at all (`experimental = "on"`) is a config error like any other and stops the
start. A section, and any token file it names, is read once, at start: change it, then restart Thalamus.

The code lives in `src/thalamus/experimental/<name>/`, its tests in `tests/experimental/<name>/`.

| Name | What it does |
|---|---|
| [`systemone_proxy`](systemone-proxy.md) | A System One proxy for a decision model behind Hindsight |
