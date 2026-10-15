# Adding or removing a source

A source is one folder under `src/knowledge_proxy/sources/<type>/`. It never imports another
source, `interfaces/`, or FastMCP server APIs (an upstream `fastmcp.Client` is fine).

## Add a source

1. Create `sources/<type>/` with:
   - `config.py`: a `StrictModel` for the `[sources.<name>]` section (`type: Literal["<type>"]`,
     `purpose: str`, `trust: Trust`, secret references as `<key>_env` / `<key>_file`). Declare both
     secret fields (`StrictModel` forbids extras). In `build`, `core.config.parse_section` validates the
     section and `core.config.section_secret` reads a secret; both name the source in their errors.
   - `__init__.py`: a class implementing `core.source.Source` (`name`, `trust`, `purpose`,
     `capabilities()`, `start()`, `stop()`, `smoke()`) and
     `build(name, section, app) -> Source`. `source.name` must equal the config instance name
     (enforced at startup).
   - Capabilities return `core.envelope.Envelope`; expected failures raise `SourceError`.
   - `core.source` has the small shared helpers: `elapsed_ms` (smoke latency), `describe` (an exception
     as `Type: message` for the smoke detail) and `one_line` (upstream text for the log, never for clients).
   - Follow the rules in the `Source` docstring (`core/source.py`): no I/O while building,
     `start()` returns quickly, `capabilities()` is pure, `smoke()` never raises and works without
     `start()`, `SourceError` texts reach the client verbatim (no secrets, no internal URLs).
   - Tool names must be unique across all sources; startup fails on a collision. Name tools
     `<name>_<verb>`.
   - Optional: `core.drift.HasContract` (`lock_path`, `used_by`, `contract()`) gives you
     `kp upstream diff/accept`. For the runtime drift check (at start and every interval, the
     `upstream_drift` notice) give the source a `core.drift.DriftWatch(self, interval)`: start and
     stop it with the source, pass `watch.notices` to the envelopes, and use `watch.current()`
     with `smoke_warnings()` in `smoke()` (see `HindsightSource`).
   - Optional: `core.search_all.Searchable` (`async search_hits(query) -> Envelope`) lets the source take part
     in `memory_search_all` (spec §11a): a bounded list of candidates with their full text (no snippets: the
     common rerank picks each hit's best window), in the source's own order, with its warnings and `stale` as
     its tools return them. Name a date in `meta` after what it means (`updated`, `date`, `indexed`).
     `meta.score` belongs to `memory_search_all`: it replaces a source's own `score` with the common rerank's
     and drops it when that rerank fails (another scale).
2. Register it in `core/registry.py` → `_builders()`: two lines (a local import and a dict entry).
3. Add a config section and grant clients `<name>:read`.
4. Tests next to the others under `tests/sources/<type>/`.

## Remove a source

Delete the folder, the registry lines, the config section, the client scopes and
`tests/sources/<type>/`. Startup fails on leftover scopes, so nothing is silently granted.
