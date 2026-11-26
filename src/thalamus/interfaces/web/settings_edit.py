"""The forms of `[semantic]` and `[search_all]` (plan 19, task 8), linked from their cards on the page Sources. Each
field comes from the section's model (fields.section_fields): its help is the model's description, its default the
placeholder; a required one left empty is refused. The token pairs of `[semantic]` (`embed_`, `rerank_`) are the
token widgets of the source forms with their prefix; a pasted token goes to `secrets/semantic-<prefix>token`.

A save works as on the source forms (sources_edit._save): the own file only, probe-loaded (probe_config checks both
sections, and that `[search_all]` has `[semantic]`), what equals the default left out, then back to the section's
card on the page Sources; a refusal shows the form again with status 400 and the inputs, never a pasted token.
Removing `[semantic]` while `[search_all]` is there is refused: it needs `[semantic]`'s reranker."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import tomlkit
from pydantic import BaseModel
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from thalamus.core.search_all import SearchAllConfig
from thalamus.core.semantic import SemanticConfig
from thalamus.core.stand import Stand
from thalamus.core.toml_edit import remove_table, set_table
from thalamus.interfaces.web.fields import REQUIRED, read_form, section_fields
from thalamus.interfaces.web.forms import Form, Refusal, Refused, translated
from thalamus.interfaces.web.language import current_language
from thalamus.interfaces.web.render import render, text
from thalamus.interfaces.web.sources_edit import (
    _advanced,
    _current,
    _form,
    _found,
    _inputs,
    _Pending,
    _save,
    _token,
    _token_state,
    _token_values,
)
from thalamus.interfaces.web.state import web_state

TOKENS = ("embed_", "rerank_")  # the token pairs of [semantic]: <prefix>token_env, <prefix>token_file
SECTIONS: dict[str, tuple[type[BaseModel], tuple[str, ...]]] = {
    "semantic": (SemanticConfig, TOKENS),
    "search_all": (SearchAllConfig, ()),
}


def _token_keys(tokens: tuple[str, ...]) -> set[str]:
    return {f"{prefix}token_{part}" for prefix in tokens for part in ("env", "file")}


def settings_page(stand: Stand, section: str) -> dict[str, Any] | None:
    """The form of the own file's `[section]` (a new one while there is none); None for another section. Its parts
    in model order: each field's row, and a token's widget where its `token_env` is."""
    if section not in SECTIONS:
        return None
    model, tokens = SECTIONS[section]
    table: Mapping[str, Any] | None = getattr(stand.config, section)
    current = table or {}
    rows, values = _advanced(section_fields(model, _token_keys(tokens)), current)
    by_key = {row["field"].key: row for row in rows}
    widgets = {f"{prefix}token_env": prefix for prefix in tokens}
    parts = [
        {"token": widgets[key]} if key in widgets else {"row": by_key[key]}
        for key in model.model_fields
        if key in widgets or key in by_key
    ]
    page: dict[str, Any] = {
        "section": section,
        "title": f"sources.{section}.title",
        "action": f"/settings/{section}",
        "delete": f"/settings/{section}/delete" if table is not None else None,
        "tokens": tokens,
        "parts": parts,
        "token_help": {prefix: model.model_fields[f"{prefix}token_env"].description or "" for prefix in tokens},
        "values": values,
    }
    for prefix in tokens:
        page[f"{prefix}token"] = _token_state(current, prefix)
        page["values"] |= _token_values(current, prefix)
    return page


def _page(request: Request, page: dict[str, Any], refusal: Refusal | None = None, inputs=None) -> Response:
    """The form page; refused, with status 400 and the inputs filled in again, never a pasted token of the
    section's prefixes."""
    values = {**page["values"], **(_inputs(inputs, page["tokens"]) if inputs is not None else {})}
    form = Form(values, translated(request, refusal))
    status = 200 if refusal is None else 400
    check = web_state(request).check
    return render(request, "settings_form.html", status=status, nav="sources", form=form, page=page, check=check)


def _location(section: str) -> str:
    return f"/sources?saved=1#settings-{section}"


async def settings_form(request: Request) -> Response:
    stand = web_state(request).live.current
    return _page(request, _found(settings_page(stand, request.path_params["section"])))


async def save_settings(request: Request) -> Response:
    stand = web_state(request).live.current
    section = request.path_params["section"]
    page = _found(settings_page(stand, section))
    model, tokens = SECTIONS[section]
    form = await _form(request)

    def refused(refusal: Refusal) -> Response:
        return _page(request, page, refusal, form)

    values, errors = read_form(section_fields(model, _token_keys(tokens)), form)
    if errors:
        required = text(current_language(request), "settings.errors.required")
        errors = {key: required if error == REQUIRED else error for key, error in errors.items()}
        return refused(Refusal("settings.errors.fields", errors=errors))
    pending = _Pending()

    def change(doc: tomlkit.TOMLDocument) -> None:
        current = _current(doc, section) or {}
        keys = dict(values)
        for prefix in tokens:
            keys |= _token(form, current, section, "", pending, prefix)
        set_table(doc, [section], {key: keys[key] for key in model.model_fields if key in keys})

    return await _save(request, change, pending, _location(section), refused)


async def delete_settings(request: Request) -> Response:
    stand = web_state(request).live.current
    section = request.path_params["section"]
    page = _found(settings_page(stand, section))

    def change(doc: tomlkit.TOMLDocument) -> None:
        if section == "semantic" and "search_all" in doc:
            raise Refused("settings.errors.search_all_needs_semantic")
        remove_table(doc, [section])

    return await _save(request, change, _Pending(), _location(section), lambda r: _page(request, page, r))


routes = [
    Route("/settings/{section}", settings_form),
    Route("/settings/{section}", save_settings, methods=["POST"]),
    Route("/settings/{section}/delete", delete_settings, methods=["POST"]),
]
