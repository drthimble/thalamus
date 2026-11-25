"""The page "Access" (GET /access): every user's tokens, with "Delete", and the three forms that make one for Claude
Code, Claude Desktop or another client (GET /access/new?kind=<kind>: user, name and `wait`, each with its default).

A new token is shown once, in the answer to its form (POST /access/new, `Cache-Control: no-store`), with the snippets
that connect the client (snippets); the page lists only user, name, kind, `wait` and its times. The token is never
logged, never in a URL and never stored: the database holds its SHA-256 (UserDb.add_token). Deleting a token (POST
/access/<user>/<name>/delete) locks it out: the MCP server checks the database on every request, so the client is
refused from its next one. A refused form comes back with status 400, its inputs and the message.

As on the other pages, the data comes from functions without a request (token_rows, new_form); the routes check,
save and render."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from thalamus.core.config import parse_duration, valid_name
from thalamus.core.userdb import DbError, TokenRow, UserDb
from thalamus.interfaces.web.language import current_language
from thalamus.interfaces.web.render import render, text
from thalamus.interfaces.web.snippets import DEFAULT_WAIT, KINDS, snippets
from thalamus.interfaces.web.sources_edit import Form, Refusal
from thalamus.interfaces.web.state import web_state

NO_STORE = {"Cache-Control": "no-store"}  # the answer that shows a token: never kept by the browser


@dataclass(frozen=True)
class TokenView:
    """A token as the page lists it: never the token itself."""

    user: str
    name: str
    kind: str
    wait: str  # "40s"; "" = wait until the end
    created: str  # local time, to the minute
    last_used: str  # "" = never


class Refused(Exception):
    def __init__(self, key: str, field: str = "", **params: Any) -> None:
        super().__init__(key)
        self.refusal = Refusal(key, field, params=params)


def _seconds(wait: float | None) -> str:
    return "" if wait is None else f"{wait:g}s"


def _when(stamp: str | None) -> str:
    """An ISO time of the database in local time, to the minute; "" for none."""
    if not stamp:
        return ""
    try:
        return datetime.fromisoformat(stamp).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return stamp


def _view(row: TokenRow) -> TokenView:
    return TokenView(row.user, row.name, row.kind, _seconds(row.wait), _when(row.created), _when(row.last_used))


# --- the data of the page and its forms (no request; the template makes the texts) ---


def token_rows(db: UserDb) -> list[TokenView]:
    """Every user's tokens, by user and name."""
    return [_view(row) for row in db.tokens()]


def new_form(db: UserDb, kind: str) -> dict[str, Any] | None:
    """The form that makes a token of `kind`: the users to choose from, the first one chosen, the kind as the name,
    the kind's default `wait`; None for an unknown kind."""
    if kind not in KINDS:
        return None
    users = [user.name for user in db.users()]
    return {
        "kind": kind,
        "users": [(name, name) for name in users],
        "values": {"kind": kind, "user": users[0] if users else "", "name": kind, "wait": _seconds(DEFAULT_WAIT[kind])},
    }


def _wait(form: Mapping[str, str], kind: str) -> float | None:
    """The form's `wait` in seconds: the kind's default without the field, None for an empty one."""
    if "wait" not in form:
        return DEFAULT_WAIT[kind]
    value = form["wait"].strip()
    if not value:
        return None
    try:
        seconds = parse_duration(value)
    except ValueError:
        raise Refused("tokens.errors.wait", "wait") from None
    if seconds <= 0:
        raise Refused("tokens.errors.wait", "wait")
    return seconds


# --- the routes ---


async def page(request: Request) -> Response:
    return render(
        request,
        "tokens.html",
        nav="tokens",
        tokens=token_rows(web_state(request).db),
        kinds=KINDS,
        deleted=request.query_params.get("deleted") == "1",
    )


def _form_page(request: Request, form_data: dict[str, Any], refusal: Refusal | None = None, inputs=None) -> Response:
    values = {**form_data["values"], **(inputs or {})}
    if refusal is not None and not refusal.core:
        refusal = replace(refusal, message=text(current_language(request), refusal.message, **refusal.params))
    status = 200 if refusal is None else 400
    form = Form(values, refusal)
    return render(request, "token_new.html", status=status, nav="tokens", form=form, page=form_data)


def _found(form_data: dict[str, Any] | None) -> dict[str, Any]:
    if form_data is None:
        raise HTTPException(404)
    return form_data


async def new(request: Request) -> Response:
    return _form_page(request, _found(new_form(web_state(request).db, request.query_params.get("kind", ""))))


async def create(request: Request) -> Response:
    """Make the token and show it once with its snippets; a refused form comes back with status 400."""
    state = web_state(request)
    form = {key: value for key, value in (await request.form()).items() if isinstance(value, str)}
    kind = form.get("kind", "")
    form_data = _found(new_form(state.db, kind))
    user, name = form.get("user", ""), form.get("name", "").strip()
    try:
        if not valid_name(name):
            raise Refused("tokens.errors.name", "name")
        if user not in {value for value, _ in form_data["users"]}:
            raise Refused("tokens.errors.user", "user")
        wait = _wait(form, kind)
        async with state.edit_lock:
            if any(row.user == user and row.name == name for row in state.db.tokens()):
                raise Refused("tokens.errors.exists", "name", name=name)
            token = state.db.add_token(user, name, kind, wait)  # type: ignore[arg-type]
    except Refused as exc:
        return _form_page(request, form_data, exc.refusal, form)
    except DbError as exc:  # names users and tokens by name only, never a value of the form
        return _form_page(request, form_data, Refusal(str(exc), core=True), form)
    server = state.live.current.config.server.name
    shown = snippets(kind, name=server, port=state.port, token=token)
    return render(
        request,
        "token_new.html",
        headers=NO_STORE,
        nav="tokens",
        page=form_data,
        created={"user": user, "name": name, "token": token, "snippets": shown},
    )


async def delete(request: Request) -> Response:
    state = web_state(request)
    async with state.edit_lock:
        state.db.delete_token(request.path_params["user"], request.path_params["name"])
    return RedirectResponse("/access?deleted=1#tokens", status_code=303)


routes = [
    Route("/access", page),
    Route("/access/new", new),
    Route("/access/new", create, methods=["POST"]),
    Route("/access/{user}/{name}/delete", delete, methods=["POST"]),
]
