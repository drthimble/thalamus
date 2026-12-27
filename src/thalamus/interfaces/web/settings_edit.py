"""The forms of `[semantic]` and `[search_all]` (plan 19, task 8), folded in their cards on the tab Search & server of
the page Sources (settings_forms); their POST routes are here. Each
field comes from the section's model (fields.section_fields): its help is a catalog text, its default the
placeholder; a required one left empty is refused. The token pairs of `[semantic]` (`embed_`, `rerank_`) are the
token widgets of the source forms with their prefix; a pasted token goes to `secrets/semantic-<prefix>token`.

A save works as on the source forms (sources_edit._save): the own file only, probe-loaded (probe_config checks both
sections, and that `[search_all]` has `[semantic]`), what equals the default left out, then back to the section's
card on the tab Search & server; a refusal shows that tab with the form unfolded, status 400 and the inputs, never a
pasted token.
Removing `[semantic]` while `[search_all]` is there is refused: it needs `[semantic]`'s reranker.

`[server]` has a form too, but no "Remove" (its defaults always count): `host` offers the app's two addresses
(launcher.APP_HOSTS), `public_host` the address the snippets on page Access name. Its changes take effect at the next
start, `log_queries` and `public_host` at once."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

import tomlkit
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from thalamus.app.launcher import APP_HOSTS
from thalamus.core.config import ServerConfig
from thalamus.core.config_edit import remove_table, set_table
from thalamus.core.search_all import SearchAllConfig
from thalamus.core.semantic import SemanticConfig
from thalamus.core.stand import Stand
from thalamus.interfaces.web.fields import REQUIRED, FormField, read_form, section_fields
from thalamus.interfaces.web.forms import Form, Refusal, Refused
from thalamus.interfaces.web.language import current_language
from thalamus.interfaces.web.render import text
from thalamus.interfaces.web.sources_edit import (
    _advanced,
    _current,
    _form,
    _found,
    _Pending,
    _refused,
    _save,
    _token,
    _token_state,
    _token_values,
)
from thalamus.interfaces.web.sources_render import EntryForm
from thalamus.interfaces.web.state import app_state

TOKENS = ("embed_", "rerank_")  # the token pairs of [semantic]: <prefix>token_env, <prefix>token_file
SECTIONS: dict[str, tuple[type[BaseModel], tuple[str, ...]]] = {
    "semantic": (SemanticConfig, TOKENS),
    "search_all": (SearchAllConfig, ()),
    "server": (ServerConfig, ()),
}
# The groups of a section's form, each a heading (a catalog key under settings.group) over its keys in this order; a
# group "advanced" folds under "Advanced". A section without groups shows its keys in model order, one group.
GROUPS: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "semantic": (
        ("embed", ("embed_url", "embed_model", "embed_token_env")),
        ("rerank", ("rerank_url", "rerank_model", "rerank_token_env")),
        ("advanced", (
            "batch_size", "max_concurrent", "query_timeout", "index_timeout",
            "embed_max_chars", "rerank_candidates", "rerank_max_chars",
        )),
    ),
    "server": (
        ("", ("host", "port", "public_host", "name", "log_queries")),
        ("advanced", ("job_ttl", "max_running_jobs", "max_jobs")),
    ),
}


def _token_keys(tokens: tuple[str, ...]) -> set[str]:
    return {f"{prefix}token_{part}" for prefix in tokens for part in ("env", "file")}


def _section_fields(section: str) -> list[FormField]:
    """The form's fields of `[section]`; the app's `[server] host` is a choice: the default 127.0.0.1 or 0.0.0.0."""
    model, tokens = SECTIONS[section]
    fields = section_fields(model, _token_keys(tokens), section)
    if section == "server":
        default = ServerConfig.model_fields["host"].default
        hosts = tuple(host for host in dict.fromkeys(APP_HOSTS.values()) if host != default)  # beside "default: …"
        fields = [replace(f, kind="choice", choices=hosts, adapter=None) if f.key == "host" else f for f in fields]
    return fields


def _table(stand: Stand, section: str) -> Mapping[str, Any] | None:
    """The own file's `[section]` as written; `[server]` is always there (its defaults count): the keys it sets."""
    if section == "server":
        server = stand.config.server
        return {key: getattr(server, key) for key in ServerConfig.model_fields if key in server.model_fields_set}
    return getattr(stand.config, section)


def settings_page(stand: Stand, section: str) -> dict[str, Any] | None:
    """The form of the own file's `[section]` (a new one while there is none); None for another section. Its groups
    (GROUPS) of parts: each field's row, and a token's widget where its `token_env` is."""
    if section not in SECTIONS:
        return None
    model, tokens = SECTIONS[section]
    table = _table(stand, section)
    current = table or {}
    rows, values = _advanced(_section_fields(section), current)
    by_key = {row["field"].key: row for row in rows}
    widgets = {f"{prefix}token_env": prefix for prefix in tokens}

    def part(key: str) -> dict[str, Any]:
        return {"token": widgets[key]} if key in widgets else {"row": by_key[key]}

    shown = [key for key in model.model_fields if key in widgets or key in by_key]
    layout = GROUPS.get(section, (("", tuple(shown)),))
    groups = [{"name": name, "parts": [part(key) for key in keys if key in shown]} for name, keys in layout]
    page: dict[str, Any] = {
        "what": "settings",
        "section": section,
        "title": f"sources.{section}.title",
        "action": f"/settings/{section}",
        "delete": f"/settings/{section}/delete" if table is not None and section != "server" else None,
        "tokens": tokens,
        "groups": groups,
        "token_help": {prefix: f"fields.{section}.{prefix}token_env" for prefix in tokens},  # catalog keys
        "values": values,
    }
    for prefix in tokens:
        page[f"{prefix}token"] = _token_state(current, prefix)
        page["values"] |= _token_values(current, prefix)
    return page


def settings_forms(stand: Stand) -> dict[str, EntryForm]:
    """The forms of the tab Search & server by anchor: settings-<section> for each section of SECTIONS."""
    pages = {f"settings-{section}": settings_page(stand, section) for section in SECTIONS}
    return {at: EntryForm(at, page, Form(page["values"], at=at)) for at, page in pages.items() if page is not None}


async def _settings(
    request: Request, page: dict[str, Any], refusal: Refusal, inputs: Mapping[str, str] | None = None
) -> Response:
    """The tab Search & server with this form unfolded, refused; never a pasted token of the section's prefixes."""
    at = f"settings-{page['section']}"
    forms = settings_forms(app_state(request).live.current)
    return await _refused(request, "search", at, page, refusal, inputs, prefixes=page["tokens"], forms=forms)


def _location(section: str) -> str:
    return f"/sources/search?saved=1&open=settings-{section}#settings-{section}"


async def save_settings(request: Request) -> Response:
    stand = app_state(request).live.current
    section = request.path_params["section"]
    page = _found(settings_page(stand, section))
    model, tokens = SECTIONS[section]
    form = await _form(request)

    async def refused(refusal: Refusal) -> Response:
        return await _settings(request, page, refusal, form)

    values, errors = read_form(_section_fields(section), form)
    if errors:
        required = text(current_language(request), "settings.errors.required")
        errors = {key: required if error == REQUIRED else error for key, error in errors.items()}
        return await refused(Refusal("settings.errors.fields", errors=errors))
    pending = _Pending()

    def change(doc: tomlkit.TOMLDocument) -> None:
        current = _current(doc, section) or {}
        keys = dict(values)
        for prefix in tokens:
            keys |= _token(form, current, section, "", pending, prefix)
        set_table(doc, [section], {key: keys[key] for key in model.model_fields if key in keys})

    return await _save(request, change, pending, _location(section), refused)


async def delete_settings(request: Request) -> Response:
    stand = app_state(request).live.current
    section = request.path_params["section"]
    page = _found(settings_page(stand, section))
    if page["delete"] is None:
        raise HTTPException(404)

    def change(doc: tomlkit.TOMLDocument) -> None:
        if section == "semantic" and "search_all" in doc:
            raise Refused("settings.errors.search_all_needs_semantic")
        remove_table(doc, [section])

    async def refused(refusal: Refusal) -> Response:
        return await _settings(request, page, refusal)

    return await _save(request, change, _Pending(), _location(section), refused)


routes = [
    Route("/settings/{section}", save_settings, methods=["POST"]),
    Route("/settings/{section}/delete", delete_settings, methods=["POST"]),
]
