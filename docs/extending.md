# Adding or removing a source

A source is one folder under `src/knowledge_proxy/sources/<type>/`. It never imports another
source, `interfaces/`, or FastMCP server APIs (an upstream `fastmcp.Client` is fine).

## Add a source

1. Create `sources/<type>/` with:
   - `config.py`: a `StrictModel` for the `[sources.<name>]` section (`type: Literal["<type>"]`,
     `purpose: str`, `trust: Trust`, secret references as `<key>_env` / `<key>_file`).
   - `__init__.py`: a class implementing `core.source.Source` (`name`, `trust`, `purpose`,
     `capabilities()`, `start(disable)`, `stop()`, `smoke()`) and
     `build(name, section, app) -> Source`.
   - Capabilities return `core.envelope.Envelope`; expected failures raise `SourceError`.
   - Follow the rules in the `Source` docstring (`core/source.py`): no I/O while building, `start()` returns quickly, `capabilities()` is pure, `smoke()` never raises and works without `start()`, `SourceError` texts reach the client verbatim (no secrets, no internal URLs).
   - Tool names must be unique across all sources; startup fails on a collision. Name tools `<name>_<verb>`.
   - Optional: implement `core.drift.HasContract` (`lock_path`, `used_by`, `contract()`) to get
     drift detection and `kp upstream diff/accept`.
2. Register it in `core/registry.py` → `_builders()`: one line.
3. Add a config section and grant clients `<name>:read`.
4. Tests next to the others under `tests/sources/<type>/`.

## Remove a source

Delete the folder, the registry line, the config section and the client scopes. Startup fails on
leftover scopes, so nothing is silently granted.
