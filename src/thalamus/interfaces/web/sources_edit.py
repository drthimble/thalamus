"""The forms of the page "Sources" (plan 16, task 9): own connections, own sources with their generated "Advanced"
part (fields.advanced_fields) and overrides of included sources. Each folds under its row in its tab of the page, the
forms that add one under the list (tab_forms); their POST routes are here.

A save changes only the own file (state.instance.config_path, never an included one), under state.edit_lock: the change
is applied to the file read afresh, probe-loaded against the live state's included files, written atomically
(ConfigEditor), and the live state reloads; then back to the entry's tab at its anchor (`?saved=1`: the page says
whether the reload took it). A refusal shows the tab again with that form unfolded (sources_render.render_tab),
status 400, the inputs and the message, and the file stays as it was. A key whose value equals the default is left out
of the file, so the default applies.

Tokens: `token_mode` keeps the token, takes a pasted one, names an environment variable or sets none. A pasted token
goes to `secrets/<table>-<name>-token` (write_secret) once the probe has accepted the draft, right before the file is
replaced; it never appears in a response, and a refused form is shown without it. A token file stays when the mode
changes: no secret is deleted without need. A table with more than one token (`[semantic]`) names its fields and keys
with a prefix (`embed_token_mode`, `embed_token_file`, `secrets/semantic-embed_token`).

The override form shows what the included file yields as placeholders and "as included" choices: what is left empty
stays out of the own file.

As on the page itself, a form's data comes from a function without a request (connection_page, source_page,
override_page); the routes check, save and render. The forms of `[semantic]` and `[search_all]` (settings_edit)
use the same helpers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import tomlkit
from pydantic_core import PydanticUndefined
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from thalamus.core.config import ConfigError, source_kind, valid_name
from thalamus.core.connections import CONNECTION_KINDS, SOURCE_KEY
from thalamus.core.envelope import Trust
from thalamus.core.registry import source_models
from thalamus.core.resolve import SourceSpec, resolve
from thalamus.core.stand import Stand
from thalamus.core.toml_edit import ConfigEditor, probe_config, remove_table, set_table, write_secret
from thalamus.forges import FORGES
from thalamus.interfaces.web.fields import PREFIX, FormField, advanced_fields, flatten, nest, read_form, show
from thalamus.interfaces.web.forms import Form, Refusal, Refused, translated
from thalamus.interfaces.web.sources import env_name, source_token
from thalamus.interfaces.web.sources_render import EntryForm, Tab, render_tab
from thalamus.interfaces.web.state import WebState, web_state

NEW = "new"  # the last part of the address a new entry's form posts to (with the field `new`)
TABLE = {key: table for table, key in SOURCE_KEY.items()}  # source kind -> its connections' table
KIND_LABELS = {"wiki": "Wiki", "wikis": "Wiki", "hindsight": "Hindsight", "lightrag": "LightRAG"}
# The fields of each connection's form, in its model's order: all but the token pair.
CONNECTION_FIELDS = {
    kind: tuple(key for key in model.model_fields if key not in ("token_env", "token_file"))
    for kind, model in CONNECTION_KINDS.items()
}
URL_EXAMPLES = {"hindsight": "http://localhost:8888", "lightrag": "http://localhost:9621"}  # a server's usual address
WRITE_MODES = ("pr_only", "direct_write")  # a wiki's modes beside the default "read"


@dataclass
class _Secret:
    """A pasted token, written by the probe once the draft is accepted."""

    file_name: str
    value: str


@dataclass
class _Pending:
    secrets: list[_Secret] = field(default_factory=list)


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _token_state(table: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    """What a form shows of the token `<prefix>token` (secret_state in _forms.html): its environment variable or
    whether it is set. A `token_env` that is no variable name may be the token itself: it counts as set, never
    shown."""
    env = table.get(f"{prefix}token_env")
    if name := env_name(env):
        return {"key_env": name, "key_set": True}
    return {"key_env": "", "key_set": bool(env or table.get(f"{prefix}token_file"))}


def _token_values(table: Mapping[str, Any], prefix: str = "") -> dict[str, str]:
    state = _token_state(table, prefix)
    return {f"{prefix}token_mode": "keep" if state["key_set"] else "none", f"{prefix}token_env": state["key_env"]}


def _token(
    form: Mapping[str, str], current: Mapping[str, Any], table: str, name: str, pending: _Pending, prefix: str = ""
) -> dict:
    """The keys of the token `<prefix>token` by the form's `<prefix>token_mode`: `current`'s (keep), a pasted
    token's file (pending: the probe writes it), an environment variable, or none. The messages never repeat a
    value."""
    mode_key, value_key, env_key, file_key = (f"{prefix}token_{part}" for part in ("mode", "value", "env", "file"))
    mode = form.get(mode_key) or "none"
    if mode == "keep":
        return {key: current[key] for key in (env_key, file_key) if current.get(key)}
    if mode == "paste":
        value = form.get(value_key, "").strip()
        if not value:
            raise Refused("sources.edit.errors.token_empty", value_key)
        if not (value.isascii() and value.isprintable()):
            raise Refused("sources.edit.errors.token_printable", value_key)
        secret = _Secret("-".join(filter(None, (table, name, f"{prefix}token"))), value)
        pending.secrets.append(secret)
        return {file_key: f"secrets/{secret.file_name}"}
    if mode == "env":
        if not env_name(form.get(env_key, "").strip()):
            raise Refused("sources.edit.errors.token_env", env_key)
        return {env_key: form[env_key].strip()}
    if mode == "none":
        return {}
    raise Refused("sources.edit.errors.token_mode", mode_key)


def _inputs(form: Mapping[str, str], prefixes: tuple[str, ...] = ("",)) -> dict[str, str]:
    """A refused form's inputs to fill in again: never a pasted token, nor a `token_env` that is no variable name
    (it may be the token); `prefixes` those of the form's tokens."""
    inputs = {key: value for key, value in form.items() if key not in {f"{p}token_value" for p in prefixes}}
    for prefix in prefixes:
        if not env_name(inputs.get(f"{prefix}token_env", "").strip()):
            inputs[f"{prefix}token_env"] = ""
    return inputs


def _current(doc: Mapping[str, Any], *keys: str) -> dict[str, Any] | None:
    """The table at `keys` of the file, as plain values; None if there is none."""
    item: Any = doc
    for key in keys:
        if not isinstance(item, Mapping) or key not in item:
            return None
        item = item[key]
    if not isinstance(item, Mapping):
        return None
    return item.unwrap() if hasattr(item, "unwrap") else dict(item)


def _reason(exc: Exception) -> str:
    """The message of a refused change: a ConfigError's text as raised (coded: shown in the page's language), any
    other without pydantic's links."""
    if isinstance(exc, ConfigError):
        return exc.text
    return "\n".join(line for line in str(exc).splitlines() if "errors.pydantic.dev" not in line)


def _model_default(kind: str, key: str) -> Any:
    return source_models()[kind].model_fields[key].default


def _default_purpose(kind: str, trust: str) -> str:
    """The purpose a source of `kind` gets without one of its own; `trust` empty: the kind's default trust."""
    return source_models()[kind].default_purpose(Trust(trust or _model_default(kind, "trust")))


# --- the data of the form pages (no request; the template makes the texts) ---


def connection_page(stand: Stand, kind: str, name: str | None) -> dict[str, Any] | None:
    """The form of the own connection [kind.name], or of a new one (name None); None if there is no such
    connection in the own file or no such kind."""
    if kind not in CONNECTION_KINDS:
        return None
    table: Mapping[str, Any] = {}
    if name is not None:
        table = stand.config.connections.get(kind, {}).get(name)  # type: ignore[assignment]
        if table is None:
            return None
    values = {key: _text(table.get(key)) for key in CONNECTION_FIELDS[kind]}
    if name is None and "forge" in values:
        values["forge"] = next(iter(FORGES))
    return {
        "what": "connection",
        "kind": kind,
        "label": KIND_LABELS[kind],
        "name": name,
        "action": f"/sources/connection/{kind}/{name or NEW}",
        "delete": f"/sources/connection/{kind}/{name}/delete" if name else None,
        "fields": CONNECTION_FIELDS[kind],
        "forges": [(forge, cls.NAME) for forge, cls in FORGES.items()],
        "example": URL_EXAMPLES.get(kind, ""),
        "token": _token_state(table),
        "values": {"name": name or "", **values, **_token_values(table)},
    }


def _connection_choices(stand: Stand, kind: str, current: str) -> list[tuple[str, str]]:
    """The connections of a source of `kind`: the own ones, then those of the included files (the file named), and
    `current` if it is none of them (its connection is gone: kept, the page warns)."""
    table = TABLE[kind]
    choices = [(name, name) for name in stand.config.connections.get(table, {})]
    for path, inc in stand.included.items():
        choices += [(name, f"{name} ({path.name})") for name in inc.connections.get(table, {})]
    seen: set[str] = set()
    unique = [(value, text) for value, text in choices if not (value in seen or seen.add(value))]
    if current and current not in seen:
        unique.append((current, current))
    return unique


def _advanced(fields: list[FormField], section: Mapping[str, Any]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """The rows of `fields` (field, its default as shown, the choices of a select after "the default", whether the
    file sets it: never said of a required field, which it always sets) and the form values `adv.<key>` of what
    `section` sets: a source's "Advanced" part, or a section of its own (settings_edit)."""
    flat = flatten(section)
    rows, values = [], {}
    for f in fields:
        choices = ("true", "false") if f.kind == "bool" else f.choices
        changed = f.key in flat and not f.required
        rows.append({"field": f, "default": show(f, f.default), "choices": choices, "changed": changed})
        if f.key in flat:
            values[PREFIX + f.key] = show(f, flat[f.key])
    return rows, values


def source_page(stand: Stand, name: str | None, kind: str | None = None) -> dict[str, Any] | None:
    """The form of the own source `name` (one with a connection key), or of a new source of `kind` (name None);
    None if there is none. The token says when the effective one comes through the connection."""
    section: Mapping[str, Any] = {}
    if name is not None:
        section = stand.config.sources.get(name)  # type: ignore[assignment]
        table = source_kind(section) if section is not None else None
        if table is None:
            return None
        kind = SOURCE_KEY[table]
    if kind not in TABLE:
        return None
    trust = section.get("trust")
    values = {
        "name": name or "",
        "kind": kind,
        "connection": _text(section.get(kind)),
        "bank": _text(section.get("bank")),
        "workspace": _text(section.get("workspace")),
        "purpose": _text(section.get("purpose")),
        "trust": trust if isinstance(trust, str) else "",
        "enabled": "false" if section.get("enabled") is False else "true",
        "mode": _text(section.get("mode")),
    }
    choices = _connection_choices(stand, kind, values["connection"])
    if not values["connection"] and choices:
        values["connection"] = choices[0][0]
    advanced, adv_values = _advanced(advanced_fields(kind), section)
    spec = stand.specs.get(name) if name is not None else None
    via_connection = spec is not None and source_token(section, spec) == "connection"
    return {
        "what": "source",
        "kind": kind,
        "label": KIND_LABELS[kind],
        "name": name,
        "action": f"/sources/source/{name or NEW}",
        "delete": f"/sources/source/{name}/delete" if name else None,
        "connections": choices,
        "default_trust": _model_default(kind, "trust").value,
        "default_purpose": _default_purpose(kind, values["trust"]),
        "trusts": [trust.value for trust in Trust],
        "modes": WRITE_MODES,
        "advanced": advanced,
        "token": {**_token_state(section), "via_connection": via_connection},
        "values": {**values, **adv_values, **_token_values(section)},
    }


def _included_spec(stand: Stand, name: str) -> SourceSpec | None:
    """The source the included files yield for `name` without the own file's override; None if none does."""
    sources = {key: raw for key, raw in stand.config.sources.items() if key != name}
    resolved = resolve(replace(stand.config, sources=sources), list(stand.included.values()))
    return next((spec for spec in resolved.specs if spec.name == name and spec.origin is not None), None)


def override_page(stand: Stand, name: str) -> dict[str, Any] | None:
    """The form of the override of the included source `name`: one an included file yields, or an override in the
    own file (its source may be gone); None otherwise. The fields hold only the override's own values; what the
    included file yields is the placeholder or the first, "as included" choice. The token says when the effective
    one comes through the connection."""
    section = stand.config.sources.get(name)
    if section is not None and source_kind(section) is not None:
        return None  # an own source
    spec = _included_spec(stand, name)
    if section is None and spec is None:
        return None
    section = section or {}
    included = spec.section if spec is not None else {}
    default_trust = _text(included.get("trust"))
    default_purpose = _text(included.get("purpose"))
    trust, enabled = section.get("trust"), section.get("enabled")
    values = {
        "trust": trust if isinstance(trust, str) else "",
        "purpose": _text(section.get("purpose")),
        "enabled": "false" if enabled is False else "true" if enabled is True else "",
    }
    via_connection = spec is not None and source_token(section, spec) == "connection"
    return {
        "what": "override",
        "kind": "",
        "name": name,
        "action": f"/sources/override/{name}",
        "delete": f"/sources/override/{name}/delete" if name in stand.config.sources else None,
        "default_trust": default_trust,
        "trusts": [trust.value for trust in Trust],
        "defaults": {"trust": default_trust, "purpose": default_purpose},
        "token": {**_token_state(section), "via_connection": via_connection},
        "values": {**values, **_token_values(section)},
    }


def tab_forms(stand: Stand, tab: Tab) -> dict[str, EntryForm]:
    """The forms of the tab Connections or Sources by anchor: each own connection's or each source's (an own one's,
    else the override of an included one), then per kind the one that adds an entry. Not those of the tab Search &
    server, which come from settings_edit.settings_forms (it imports this module, not the other way round): for that
    tab this returns {}, so its refusals pass `forms=` to _refused."""
    pages: dict[str, dict[str, Any] | None] = {}
    if tab == "connections":
        for kind in CONNECTION_KINDS:
            for name in stand.config.connections.get(kind, {}):
                pages[f"connection-{kind}-{name}"] = connection_page(stand, kind, name)
        for kind in CONNECTION_KINDS:
            pages[f"new-connection-{kind}"] = connection_page(stand, kind, None)
    elif tab == "sources":
        for name in dict.fromkeys([*stand.sources, *stand.config.sources]):
            pages[f"source-{name}"] = source_page(stand, name) or override_page(stand, name)
        for kind in TABLE:
            pages[f"new-source-{kind}"] = source_page(stand, None, kind)
    return {at: EntryForm(at, page, Form(page["values"], at=at)) for at, page in pages.items() if page is not None}


# --- saving ---


def _probe(state: WebState, pending: _Pending) -> Callable[[Path], None]:
    """Probe-load a draft against the live state's included files; once it passes, write the pending pasted
    tokens."""
    included = list(state.live.current.included.values())

    def probe(draft: Path) -> None:
        probe_config(draft, included)
        for secret in pending.secrets:
            write_secret(state.instance.config_path, secret.file_name, secret.value)

    return probe


async def _save(
    request: Request,
    change: Callable[[tomlkit.TOMLDocument], None],
    pending: _Pending,
    location: str,
    refused: Callable[[Refusal], Awaitable[Response]],
) -> Response:
    """Apply `change` to the own file and reload the live state, then 303 to `location`; a refusal (of the form,
    the probe or the file system) is `refused`'s page and leaves the file as it was."""
    state = web_state(request)
    async with state.edit_lock:
        editor = ConfigEditor(state.instance.config_path, _probe(state, pending))
        try:
            editor.update(change)
        except Refused as exc:
            return await refused(exc.refusal)
        except ValueError as exc:  # a ConfigError of the probe, or a table set_table cannot change
            return await refused(Refusal(_reason(exc), core=True))
        except OSError as exc:
            reason = exc.strerror or type(exc).__name__
            return await refused(Refusal("sources.edit.errors.not_written", params={"reason": reason}))
        await state.live.reload()
    return RedirectResponse(location, status_code=303)


async def _form(request: Request) -> dict[str, str]:
    return {key: value for key, value in (await request.form()).items() if isinstance(value, str)}


async def _refused(
    request: Request,
    tab: Tab,
    at: str,
    page: dict[str, Any],
    refusal: Refusal,
    inputs: Mapping[str, str] | None = None,
    prefixes: tuple[str, ...] = ("",),
    forms: dict[str, EntryForm] | None = None,
) -> Response:
    """The tab `tab` with this form unfolded at `at`, refused: status 400, the inputs filled in again (never a pasted
    token of `prefixes`) and the message in the request's language at the form; `forms` the tab's other forms
    (tab_forms by default)."""
    values = {**page["values"], **(_inputs(inputs, prefixes) if inputs is not None else {})}
    shown = translated(request, refusal)
    shown = replace(shown, at=at) if shown is not None else None
    if forms is None:
        forms = tab_forms(web_state(request).live.current, tab)
    return await render_tab(request, tab, forms, EntryForm(at, page, Form(values, shown, at)), status=400)


def _found(page: dict[str, Any] | None) -> dict[str, Any]:
    if page is None:
        raise HTTPException(404)
    return page


def _new_name(form: Mapping[str, str]) -> str:
    name = form.get("name", "").strip()
    if not valid_name(name):
        raise Refused("sources.edit.errors.name", "name")
    return name


# --- connections ---


def _connection_values(kind: str, form: Mapping[str, str]) -> dict[str, Any]:
    """The connection's keys of the form: an empty value or the default is left out."""
    model = CONNECTION_KINDS[kind]
    values = {}
    for key in CONNECTION_FIELDS[kind]:
        value = form.get(key, "").strip()
        default = model.model_fields[key].default
        if value and (default is PydanticUndefined or value != default):
            values[key] = value
    return values


async def save_connection(request: Request) -> Response:
    stand = web_state(request).live.current
    kind, path_name = request.path_params["kind"], request.path_params["name"]
    form = await _form(request)
    new = form.get("new") == "1"
    page = _found(connection_page(stand, kind, None if new else path_name))
    at = f"new-connection-{kind}" if new else f"connection-{kind}-{path_name}"

    async def refused(refusal: Refusal) -> Response:
        return await _refused(request, "connections", at, page, refusal, form)

    try:
        name = _new_name(form) if new else path_name
    except Refused as exc:
        return await refused(exc.refusal)
    values = _connection_values(kind, form)
    pending = _Pending()

    def change(doc: tomlkit.TOMLDocument) -> None:
        current = _current(doc, kind, name)
        if new and current is not None:
            raise Refused("sources.edit.errors.connection_exists", "name")
        if not new and current is None:
            raise Refused("sources.edit.errors.gone")
        set_table(doc, [kind, name], values | _token(form, current or {}, kind, name, pending))

    return await _save(request, change, pending, f"/sources/connections?saved=1&open=connection-{kind}-{name}#connection-{kind}-{name}", refused)


def _derived_users(stand: Stand, kind: str, name: str) -> list[str]:
    """The included sources of the Stand that would go with the own connection [kind.name]: the banks of included
    sinks naming it (resolve merges the own connections first), unless an included file defines one of that name to
    fall back on. An included wiki always has its own block to fall back on; lightrag is never included."""
    if kind != "hindsight" or any(name in inc.connections.get(kind, {}) for inc in stand.included.values()):
        return []
    banks = {bank.name for inc in stand.included.values() for bank in inc.banks if bank.hindsight == name}
    return [key for key, spec in stand.specs.items() if spec.origin is not None and key in banks]


async def delete_connection(request: Request) -> Response:
    stand = web_state(request).live.current
    kind, name = request.path_params["kind"], request.path_params["name"]
    page = _found(connection_page(stand, kind, name))

    async def refused(refusal: Refusal) -> Response:
        return await _refused(request, "connections", f"connection-{kind}-{name}", page, refusal)

    def change(doc: tomlkit.TOMLDocument) -> None:
        sources = _current(doc, "sources") or {}
        users = [key for key, raw in sources.items() if isinstance(raw, Mapping) and raw.get(SOURCE_KEY[kind]) == name]
        users += _derived_users(stand, kind, name)
        if users:
            raise Refused("sources.edit.errors.connection_used", names=", ".join(users))
        remove_table(doc, [kind, name])

    return await _save(request, change, _Pending(), f"/sources/connections?saved=1&open=new-connection-{kind}#connections-{kind}", refused)


# --- own sources ---


def _source_values(kind: str, form: Mapping[str, str], advanced: Mapping[str, Any]) -> dict[str, Any]:
    """The source's keys of the form, the connection first; what equals the default is left out."""
    connection = form.get("connection", "").strip()
    if not connection:
        raise Refused("sources.edit.errors.connection_missing", "connection")
    values: dict[str, Any] = {kind: connection}
    if kind == "hindsight":
        bank = form.get("bank", "").strip()
        if not bank:
            raise Refused("sources.edit.errors.bank_missing", "bank")
        values["bank"] = bank
    if kind == "lightrag" and form.get("workspace", "").strip():
        values["workspace"] = form["workspace"].strip()
    trust = form.get("trust", "")
    purpose = form.get("purpose", "").strip()
    if purpose and trust in {t.value for t in Trust} | {""} and purpose != _default_purpose(kind, trust):
        values["purpose"] = purpose  # empty or the default of the chosen trust: left out, the default applies
    if trust and trust != _model_default(kind, "trust").value:
        values["trust"] = trust
    if form.get("enabled") == "false":
        values["enabled"] = False
    mode = form.get("mode", "")
    if kind == "wiki" and mode and mode != _model_default(kind, "mode"):
        values["mode"] = mode
    return values | nest(advanced)


async def save_source(request: Request) -> Response:
    stand = web_state(request).live.current
    path_name = request.path_params["name"]
    form = await _form(request)
    new = form.get("new") == "1"
    page = _found(source_page(stand, None, form.get("kind", "")) if new else source_page(stand, path_name))
    kind = page["kind"]
    at = f"new-source-{kind}" if new else f"source-{path_name}"

    async def refused(refusal: Refusal) -> Response:
        return await _refused(request, "sources", at, page, refusal, form)

    if "reset" in form and not new:
        return await _reset(request, path_name, kind, form["reset"], refused)
    advanced, errors = read_form(advanced_fields(kind), form)
    try:
        if errors:
            raise Refused("sources.edit.errors.advanced", errors=errors)
        name = _new_name(form) if new else path_name
        values = _source_values(kind, form, advanced)
    except Refused as exc:
        return await refused(exc.refusal)
    pending = _Pending()

    def change(doc: tomlkit.TOMLDocument) -> None:
        current = _current(doc, "sources", name)
        if new and current is not None:
            raise Refused("sources.edit.errors.source_exists", "name")
        if not new and (current is None or source_kind(current) != TABLE[kind]):
            raise Refused("sources.edit.errors.gone")
        token = _token(form, current or {}, "sources", name, pending)
        set_table(doc, ["sources", name], _before_tables(values | token))

    return await _save(request, change, pending, f"/sources?saved=1&open=source-{name}#source-{name}", refused)


def _before_tables(values: Mapping[str, Any]) -> dict[str, Any]:
    """`values` with its plain keys before its tables, as TOML writes a new table's keys."""
    return {k: v for k, v in values.items() if not isinstance(v, Mapping)} | {
        k: v for k, v in values.items() if isinstance(v, Mapping)
    }


async def _reset(
    request: Request, name: str, kind: str, key: str, refused: Callable[[Refusal], Awaitable[Response]]
) -> Response:
    """Remove the "Advanced" key `key` of the source `name`; nothing else of the form is saved."""
    fields: dict[str, FormField] = {f.key: f for f in advanced_fields(kind)}
    if key not in fields:
        return await refused(Refusal("sources.edit.errors.reset_unknown"))

    def change(doc: tomlkit.TOMLDocument) -> None:
        current = _current(doc, "sources", name)
        if current is None or source_kind(current) != TABLE[kind]:
            raise Refused("sources.edit.errors.gone")
        flat = flatten(current)
        flat.pop(key, None)
        set_table(doc, ["sources", name], nest(flat))

    return await _save(request, change, _Pending(), f"/sources?saved=1&open=source-{name}#source-{name}", refused)


async def delete_source(request: Request) -> Response:
    stand = web_state(request).live.current
    name = request.path_params["name"]
    page = _found(source_page(stand, name))

    async def refused(refusal: Refusal) -> Response:
        return await _refused(request, "sources", f"source-{name}", page, refusal)

    def change(doc: tomlkit.TOMLDocument) -> None:
        current = _current(doc, "sources", name)
        if current is None or source_kind(current) is None:
            raise Refused("sources.edit.errors.gone")
        remove_table(doc, ["sources", name])

    kind = page["kind"]  # back to the card the source stood in
    return await _save(request, change, _Pending(), f"/sources?saved=1&open=new-source-{kind}#sources-{kind}", refused)


# --- overrides of included sources ---


async def save_override(request: Request) -> Response:
    stand = web_state(request).live.current
    name = request.path_params["name"]
    page = _found(override_page(stand, name))
    form = await _form(request)
    defaults = page["defaults"]
    values: dict[str, Any] = {}
    trust, purpose = form.get("trust", ""), form.get("purpose", "").strip()
    if trust and trust != defaults["trust"]:
        values["trust"] = trust
    if purpose and purpose != defaults["purpose"]:
        values["purpose"] = purpose
    if form.get("enabled") == "false":
        values["enabled"] = False
    pending = _Pending()

    def change(doc: tomlkit.TOMLDocument) -> None:
        current = _current(doc, "sources", name)
        if current is not None and source_kind(current) is not None:
            raise Refused("sources.edit.errors.gone")
        override = values | _token(form, current or {}, "sources", name, pending)
        if override:
            set_table(doc, ["sources", name], override)
        else:
            remove_table(doc, ["sources", name])

    async def refused(refusal: Refusal) -> Response:
        return await _refused(request, "sources", f"source-{name}", page, refusal, form)

    return await _save(request, change, pending, f"/sources?saved=1&open=source-{name}#source-{name}", refused)


async def delete_override(request: Request) -> Response:
    stand = web_state(request).live.current
    name = request.path_params["name"]
    page = _found(override_page(stand, name))

    def change(doc: tomlkit.TOMLDocument) -> None:
        current = _current(doc, "sources", name)
        if current is not None and source_kind(current) is not None:
            raise Refused("sources.edit.errors.gone")
        remove_table(doc, ["sources", name])

    async def refused(refusal: Refusal) -> Response:
        return await _refused(request, "sources", f"source-{name}", page, refusal)

    # the included source stays, without its override
    return await _save(request, change, _Pending(), f"/sources?saved=1&open=source-{name}#source-{name}", refused)


routes = [
    Route("/sources/connection/{kind}/{name}", save_connection, methods=["POST"]),
    Route("/sources/connection/{kind}/{name}/delete", delete_connection, methods=["POST"]),
    Route("/sources/source/{name}", save_source, methods=["POST"]),
    Route("/sources/source/{name}/delete", delete_source, methods=["POST"]),
    Route("/sources/override/{name}", save_override, methods=["POST"]),
    Route("/sources/override/{name}/delete", delete_override, methods=["POST"]),
]
