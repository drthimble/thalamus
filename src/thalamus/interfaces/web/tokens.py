"""The page "Access" (GET /access): every user's tokens, with "Delete", and under them per client (Claude Code, Claude
Desktop, Hermes Agent, another) the form that makes one, folded under "Connect …" (user, name and `wait`, each with
its default; new_form).

A new token is shown once, on top of the page that answers its form (POST /access/new, `Cache-Control: no-store`), with
the snippets that connect the client (snippets); the page lists only user, name, kind, `wait` and its times. The token
is never logged, never in a URL and never stored: the database holds its SHA-256 (UserDb.add_token). Deleting a token
(POST /access/<user>/<name>/delete) locks it out: the MCP server checks the database on every request, so the client is
refused from its next one. A refused form comes back unfolded with status 400, its inputs and the message.

As on the other pages, the data comes from functions without a request (token_rows, new_form); the routes check,
save and render."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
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


@dataclass(frozen=True)
class TokenView:
    """A token as the page lists it: never the token itself."""

    user: str
    name: str
    kind: str
    wait: str  # "40s"; "" = wait until the end
    created: str  # ISO time of the database (the template writes it in local time: local_time)
    last_used: str  # likewise; "" = never


def _seconds(wait: float | None) -> str:
    return "" if wait is None else f"{wait:g}s"


def _view(row: TokenRow) -> TokenView:
    return TokenView(row.user, row.name, row.kind, _seconds(row.wait), row.created or "", row.last_used or "")


# --- the data of the page and its forms (no request; the template makes the texts) ---


def token_rows(db: UserDb) -> list[TokenView]:
    """Every user's tokens, by user and name."""
    return [_view(row) for row in db.tokens()]


def new_form(db: UserDb, kind: str) -> dict[str, Any] | None:
    """The form that makes a token of `kind`; None for an unknown kind."""
    return _form_of([user.name for user in db.users()], kind) if kind in KINDS else None


def _form_of(users: list[str], kind: str) -> dict[str, Any]:
    """The form that makes a token of `kind`: the `users` to choose from, the first one chosen, the kind as the name,
    the kind's default `wait`; `at` its anchor, the place of its message and the start of its ids."""
    return {
        "kind": kind,
        "at": f"new-token-{kind}",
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
    refused: Form | None = None,
    created: dict[str, Any] | None = None,
) -> Response:
    """The page: the token just made on top (`created`), the list, and per kind its form (`refused` in place of its
    kind's, unfolded)."""
    db = web_state(request).db
    users = [user.name for user in db.users()]
    forms = []
    for form_data in (_form_of(users, kind) for kind in KINDS):
        form = refused if refused is not None and refused.at == form_data["at"] else None
        forms.append((form_data, form or Form(form_data["values"], at=form_data["at"])))
    return render(
        request,
        "tokens.html",
        status=status,
        headers=headers,
        nav="tokens",
        tokens=token_rows(db),
        deleted=request.query_params.get("deleted") == "1",
        forms=forms,
        refused=refused.at if refused is not None else "",
        created=created,
    )


async def page(request: Request) -> Response:
    return _page(request)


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
    server = state.live.current.config.server
    everywhere = state.address != "127.0.0.1"
    shown = snippets(
        kind, name=server.name, port=state.port, token=token, everywhere=everywhere, host=server.public_host
    )
    return _page(request, headers=NO_STORE, created={"user": user, "name": name, "token": token, "snippets": shown})


def _refused(request: Request, form_data: dict[str, Any], refusal: Refusal, inputs: Mapping[str, str]) -> Response:
    at = form_data["at"]
    shown = translated(request, refusal)
    shown = replace(shown, at=at) if shown is not None else None
    return _page(request, status=400, refused=Form({**form_data["values"], **inputs}, shown, at))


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
