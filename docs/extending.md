# Adding or removing a source kind

A source of an existing kind (wiki, Hindsight, LightRAG) needs no code: add a connection and a source to the config
([configuration.md](configuration.md)). This page is about a new kind.

A kind is one folder under `src/thalamus/sources/<kind>/`. It never imports another source, `interfaces/`, or FastMCP
server APIs (an upstream `fastmcp.Client` is fine).

## How a source is built

There is no `type` key: a source's kind is its connection key. `[sources.<name>]` names exactly one connection
(`wiki = "<connection>"`, `hindsight = …`, `lightrag = …`). Thalamus merges the source's own keys with what the
connection provides (a URL, the token pair unless the source has its own) into one flat section and hands it to the
kind's `build(name, section, app) -> Source`.

## Add a kind

Copy LightRAG, the smallest kind. `grep -rn lightrag src/thalamus/core src/thalamus/interfaces` shows every place a
kind is hard-coded; the steps below name them. Leave `INCLUDED_KINDS` in `core/include.py` alone: it lists only the
kinds Spine's file can carry.

1. `sources/<kind>/`:
   - `config.py`: a `StrictModel` for the resolved section: `purpose: str` with a default and a classmethod
     `default_purpose(trust)` returning it (the app's placeholder), `trust: Trust` with the kind's default,
     the connection's keys, both `token_env` / `token_file` (`StrictModel` forbids extras), the rest with defaults.
     Each key outside the core form gets its help line in the app's catalogs (step 3, `fields.<kind>.<key>`).
   - `__init__.py`: a class implementing `core.source.Source` and `build(name, section, app)`. In `build`,
     `core.config.parse_section` validates the section and `section_secret` (or `optional_secret`) reads the
     token; both name the source in their errors. `source.name` must equal the source's name. A rotated token is
     taken over live only from `token_file` (and `[semantic]`'s `*_token_file`), which Thalamus watches; a secret
     file under another key is read only when the source is built anew, a `token_env` value at the next start.
   - Follow the rules in the `Source` docstring (`core/source.py`): no I/O while building, `start()` returns
     quickly, `capabilities()` is pure, `smoke()` never raises and works without `start()`, `stop()` returns only
     once the instance no longer touches its data, `SourceError` texts reach the client verbatim (no secrets, no
     internal URLs). Optional: `status()` for the app's Sources page. Helpers in `core.source`: `elapsed_ms`,
     `describe`, `one_line`.
   - Logging: a foreign text (an upstream's error or answer, git's output, an exception's message) goes into a log
     line only through `core.privacy.detail()`, a traceback only as `exc_info=core.privacy.exc_info(exc)`; without
     `[server] log_queries` both hide it and the line names the error class. The scan
     `tests/core/test_privacy.py::test_no_log_call_passes_foreign_text_raw` enforces it.
   - Tools are `<name>_<verb>` and return `core.envelope.Envelope`. Each `core.capability.Capability` names its
     right as exactly `f"{source.name}:read"` or `f"{source.name}:write"`; with any other value the tool is never
     offered (only a log warning). A write tool reaches only those with the source in `write`.
   - A tool name offered twice is an error of the own file (a broken own file; see "The live state" in
     [architecture.md](architecture.md)); a source derived from an included file whose tool is taken is skipped with
     a warning.
   - Optional: `core.drift.HasContract` (`lock_path`, `used_by`, `contract()`) gives you
     `thalamus upstream diff/accept`; a `core.drift.DriftWatch(self, interval)` adds the runtime check and the
     `upstream_drift` notice (start and stop it with the source, pass `watch.notices` to the envelopes, use
     `watch.current()` with `smoke_warnings()` in `smoke()`; see `HindsightSource`).
   - Optional: `core.search_all.Searchable` (`async search_hits(query) -> Envelope`) lets the source take part
     in `memory_search_all` (V1 spec §11a): a bounded list of candidates with their full text (no snippets: the
     common rerank picks each hit's best window), in the source's own order, with its warnings and `stale` as
     its tools return them. Name a date in `meta` after what it means (`updated`, `date`, `indexed`).
2. Core:
   - `core/connections.py` → the connection model, `CONNECTION_KINDS`, `SOURCE_KEY`
   - `core/config.py` → `_TOP_LEVEL`
   - `core/resolve.py` → `SourceSpec.kind`, `_FROM_CONNECTION`, `_spec` (what the connection puts into the section)
   - `core/registry.py` → `_builders()`, `source_models()`
3. The app's Sources page (`interfaces/web/`). The connection form and the "Advanced" part of the source form are
   generated from the models; a field type the "Advanced" part cannot show raises `TypeError` (a test builds every
   form).
   - `fields.py` → `CORE_KEYS` (the keys the core form or the connection sets)
   - `sources_edit.py` → `KIND_LABELS`
   - `templates/sources.html` → the kind's label and its "add" links
   - `i18n/en.toml`, `i18n/de.toml` → `sources.edit.connection.<key>` for a new connection key, `fields.<kind>.<key>`
     for each key of the "Advanced" part (nested: `fields.<kind>.<name>.<key>`; a test asks for every one)
   - a kind-specific core field (like LightRAG's `workspace`): `templates/_source_forms.html` (the field),
     `sources_edit.py` → `source_page` (load) and `_source_values` (save), `i18n/en.toml`, `i18n/de.toml` →
     `sources.edit.source.<key>` (its label)
4. Tests: `thalamus.toml.example`, `tests/test_example_config.py` → `MODELS` (every kind of `_builders()`),
   `tests/sources/<kind>/`.
5. Add a source of the kind to the config and add it to someone's `read` (see "Rights" in
   [architecture.md](architecture.md)).

## Remove a kind

Delete the folder, its entries from steps 2 to 4, its sources and connections in the config. Leftover names in
rights (`read`/`write` of clients, users and groups) are only warnings; remove them so nobody keeps a dangling grant.
