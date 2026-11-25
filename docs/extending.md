# Adding or removing a source kind

A source of an existing kind (wiki, Hindsight, LightRAG) needs no code: add a connection and a source to the config
(see "Configuration" in the README). This page is about a new kind.

A kind is one folder under `src/thalamus/sources/<kind>/`. It never imports another source, `interfaces/`, or FastMCP
server APIs (an upstream `fastmcp.Client` is fine).

## How a source is built

There is no `type` key: a source's kind is its connection key. `[sources.<name>]` names exactly one connection
(`wiki = "<connection>"`, `hindsight = …`, `lightrag = …`); `core/connections.py` maps each connection table to its
model (`CONNECTION_KINDS`) and to that key (`SOURCE_KEY`, e.g. `wikis` → `wiki`). `core/resolve.py` merges the
source's own keys with what its connection provides (a URL, the token pair unless the source has its own) into one
flat section, the `SourceSpec`, and `core/registry.py` hands it to the kind's builder:
`build(name, section, app) -> Source` from `_builders()`.

## Add a kind

1. Create `sources/<kind>/` with:
   - `config.py`: a `StrictModel` for the resolved section: the source's own keys (`purpose: str`, `trust: Trust`
     with the kind's default, the rest with defaults) plus what the connection provides, including both secret
     fields `token_env` / `token_file` (`StrictModel` forbids extras). A `Field(description=…)` becomes the help
     text in the app (see below). In `build`, `core.config.parse_section` validates the section and
     `core.config.section_secret` (or `optional_secret` for an optional token) reads a secret; both name the
     source in their errors.
   - `__init__.py`: a class implementing `core.source.Source` (`name`, `trust`, `purpose`, `capabilities()`,
     `start()`, `stop()`, `smoke()`) and `build(name, section, app) -> Source`. `source.name` must equal the
     source's name (`registry.build_source` refuses a mismatch).
   - Capabilities return `core.envelope.Envelope`; expected failures raise `SourceError`. Each
     `core.capability.Capability` says whether it reads or writes the source: a tool that writes is offered only
     to those who have the source in `write`.
   - `core.source` has the small shared helpers: `elapsed_ms` (smoke latency), `describe` (an exception
     as `Type: message` for the smoke detail) and `one_line` (upstream text for the log, never for clients).
   - Follow the rules in the `Source` docstring (`core/source.py`): no I/O while building,
     `start()` returns quickly, `capabilities()` is pure, `smoke()` never raises and works without
     `start()`, `stop()` returns only once the instance no longer touches its data, `SourceError` texts reach the
     client verbatim (no secrets, no internal URLs). Optional: `status()` for the app's Sources page.
   - Name tools `<name>_<verb>`. A tool name offered twice: in the own file a config error (see "Live changes" in
     the README); a source derived from an included file whose tool is taken is skipped with a warning.
   - Optional: `core.drift.HasContract` (`lock_path`, `used_by`, `contract()`) gives you
     `thalamus upstream diff/accept`. For the runtime drift check (at start and every interval, the
     `upstream_drift` notice) give the source a `core.drift.DriftWatch(self, interval)`: start and
     stop it with the source, pass `watch.notices` to the envelopes, and use `watch.current()`
     with `smoke_warnings()` in `smoke()` (see `HindsightSource`).
   - Optional: `core.search_all.Searchable` (`async search_hits(query) -> Envelope`) lets the source take part
     in `memory_search_all` (spec §11a): a bounded list of candidates with their full text (no snippets: the
     common rerank picks each hit's best window), in the source's own order, with its warnings and `stale` as
     its tools return them. Name a date in `meta` after what it means (`updated`, `date`, `indexed`).
2. The connection, in `core/connections.py`: its model, an entry in `CONNECTION_KINDS` (the table name, e.g.
   `[<kind>.*]`) and in `SOURCE_KEY` (the source's key); the table name in `_TOP_LEVEL` of `core/config.py`.
3. In `core/resolve.py`: the kind in `SourceSpec.kind`, the keys the connection provides in `_FROM_CONNECTION`, and
   in `_spec` how they go into the section.
4. In `core/registry.py`: `_builders()` (a local import and a dict entry) and `source_models()` (the config model).
5. The app's Sources page: the "Advanced" part of a source form is generated from the model
   (`interfaces/web/fields.py`); list the keys the core form or the connection sets in `CORE_KEYS` there. A field
   type the form cannot show raises `TypeError` (a test builds every form). The connection form takes its fields
   from the connection model; name the kind in `KIND_LABELS` (`interfaces/web/sources_edit.py`) and in
   `templates/sources.html` (its label and the links that add a source or a connection), and add any
   kind-specific core field in `templates/_source_forms.html`.
6. `config.example.toml` and `MODELS` in `tests/test_example_config.py` (it must list every kind of
   `_builders()`), tests next to the others under `tests/sources/<kind>/`.
7. Add a source of the kind to the config and add it to someone's `read` (see "Rights" in the README).

## Remove a kind

Delete the folder, its entries from steps 2 to 6, its sources and connections in the config and
`tests/sources/<kind>/`. Leftover names in rights (`read`/`write` of clients, users and groups) are only warnings;
remove them so nobody keeps a dangling grant.
