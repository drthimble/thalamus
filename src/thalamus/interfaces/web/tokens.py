"""The page "Access" (GET /access): every user's tokens, with "Delete", and above them the select of the client
(Claude Code, Claude Desktop, Hermes Agent, another) whose "Create" opens the form that makes one inline
(GET /access?add=<kind>: user, name and `wait`, each with its default).

A new token is shown once, on top of the page that answers its form (POST /access/new, `Cache-Control: no-store`),
with the snippets that connect the client (snippets); the page lists only user, name, kind, `wait` and its times. The token is never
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
from thalamus.interfaces.web.forms import Form, Refusal, Refused, translated
from thalamus.interfaces.web.render import render
from thalamus.interfaces.web.snippets import DEFAULT_WAIT, KINDS, snippets
from thalamus.interfaces.web.state import web_state

NO_STORE = {"Cache-Control": "no-store"}  # the answer that shows a token: never kept by the browser
AT = "new-token"  # the anchor of the open form and the place of its message


@dataclass(frozen=True)
class TokenView:
    """A token as the page lists it: never the token itself."""

    user: str
    name: str
    kind: str
    wait: str  # "40s"; "" = wait until the end
    created: str  # local time, to the minute
    last_used: str  # "" = never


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


def _page(
    request: Request,
    *,
    status: int = 200,
    headers: Mapping[str, str] | None = None,
    form_data: dict[str, Any] | None = None,
    form: Form | None = None,
    created: dict[str, Any] | None = None,
) -> Response:
    """The page: the token just made on top (`created`), the open form (`form_data`, `form`), the list."""
    return render(
        request,
        "tokens.html",
        status=status,
        headers=headers,
        nav="tokens",
        tokens=token_rows(web_state(request).db),
        kinds=KINDS,
        deleted=request.query_params.get("deleted") == "1",
        form_page=form_data,
        form=form,
        created=created,
    )


async def page(request: Request) -> Response:
    """The page; `?add=<kind>` opens the form of that kind (an unknown kind opens none)."""
    form_data = new_form(web_state(request).db, request.query_params.get("add", ""))
    form = Form(form_data["values"], at=AT) if form_data is not None else None
    return _page(request, form_data=form_data, form=form)


def _found(form_data: dict[str, Any] | None) -> dict[str, Any]:
    if form_data is None:
        raise HTTPException(404)
    return form_data


async def create(request: Request) -> Response:
    """Make the token and show it once on top of the page, with its snippets; a refused form comes back open with
    status 400."""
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
        return _refused(request, form_data, exc.refusal, form)
    except DbError as exc:  # names users and tokens by name only, never a value of the form
        return _refused(request, form_data, Refusal(str(exc), core=True), form)
    server = state.live.current.config.server.name
    shown = snippets(kind, name=server, port=state.port, token=token)
    return _page(request, headers=NO_STORE, created={"user": user, "name": name, "token": token, "snippets": shown})


def _refused(request: Request, form_data: dict[str, Any], refusal: Refusal, inputs: Mapping[str, str]) -> Response:
    shown = translated(request, refusal)
    shown = replace(shown, at=AT) if shown is not None else None
    return _page(request, status=400, form_data=form_data, form=Form({**form_data["values"], **inputs}, shown, AT))


async def delete(request: Request) -> Response:
    state = web_state(request)
    async with state.edit_lock:
        state.db.delete_token(request.path_params["user"], request.path_params["name"])
    return RedirectResponse("/access?deleted=1#tokens", status_code=303)


routes = [
    Route("/access", page),
    Route("/access/new", create, methods=["POST"]),
    Route("/access/{user}/{name}/delete", delete, methods=["POST"]),
]
