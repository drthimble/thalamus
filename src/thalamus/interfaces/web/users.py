"""The page "Users & groups" (GET /users): each user and each group a folding card with its form, "New user" and
"New group" below. A user has an email (optional, for a later OAuth), `admin` (no effect locally, meant for the
container), its groups and its own rights; a group has rights. A name is fixed: renaming is deleting and creating anew.

The rights (rights_view) offer a box for `@all`, `@included` and each source of the live state in `read`, one for each
writable source in `write`, and `max_trust`. A saved name without such a source stays ticked and marked until it is
unticked (spec §5.5: it works again once the source is back), so an unchanged save keeps it.

POST /users/user and /users/group create or replace an entry (the field `new` refuses to replace one), the delete
routes remove one (a user's tokens go with it, a group's users stay); then 303 back to the page. The MCP server reads
the database on every request, so a change takes effect with the next request. A refused form comes back with status
400: the page with that card open, its inputs and the message.

As on the other pages, the data comes from functions without a request (rights_view, users_page); the routes check,
save and render."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from thalamus.core.access import Rights, SourceInfo
from thalamus.core.config import ALL, INCLUDED, valid_name
from thalamus.core.envelope import Trust
from thalamus.core.userdb import DbError, Group, User, UserDb
from thalamus.interfaces.web.forms import Form, Refusal, Refused, translated
from thalamus.interfaces.web.render import render
from thalamus.interfaces.web.state import web_state

What = Literal["user", "group"]
TRUSTS = tuple(trust.value for trust in Trust)


@dataclass(frozen=True)
class Box:
    """A box of a group of boxes: what it sends, whether it is ticked, a source's trust ("" for none) and its mark:
    "unknown" (no such source or group) or "not_writable" (a source that offers no write tool); "" for none."""

    value: str
    checked: bool
    trust: str = ""
    mark: str = ""


@dataclass(frozen=True)
class RightsView:
    """The rights fields of one form."""

    read: tuple[Box, ...]
    write: tuple[Box, ...]
    max_trust: str  # "" = no limit


@dataclass(frozen=True)
class Inputs:
    """A form as it was sent, unchecked: a user's or a group's (which has no email, admin and groups)."""

    what: What
    new: bool  # from the form "New user"/"New group": refused if the name is taken
    name: str
    email: str = ""
    admin: bool = False
    groups: tuple[str, ...] = ()
    read: tuple[str, ...] = ()
    write: tuple[str, ...] = ()
    max_trust: str = ""

    @property
    def at(self) -> str:
        """The card that shows these inputs: its anchor and the place of its message."""
        return f"new-{self.what}" if self.new else f"{self.what}-{self.name}"


@dataclass(frozen=True)
class Card:
    """A user's or group's card, or a new one's (name ""): the form's text values (name, email, admin "1"/"",
    max_trust), the boxes of a user's groups, the rights and the chips its head shows (a user's groups, a group's
    members)."""

    what: What
    name: str
    at: str
    values: dict[str, str]
    rights: RightsView
    groups: tuple[Box, ...] = ()
    chips: tuple[str, ...] = ()


@dataclass(frozen=True)
class UsersPage:
    users: list[Card]
    groups: list[Card]
    new_user: Card
    new_group: Card

    @property
    def cards(self) -> dict[str, Card]:
        """Every card by its place."""
        return {card.at: card for card in (*self.users, self.new_user, *self.groups, self.new_group)}


# --- the data of the page (no request; the template makes the texts) ---


def _boxes(offered: Mapping[str, str], chosen: Sequence[str], mark: Callable[[str], str]) -> tuple[Box, ...]:
    """A box per offered value (value -> its trust, "" for none), ticked if chosen; then a ticked box, marked, per
    chosen value that is not offered."""
    boxes = [Box(value, value in chosen, trust) for value, trust in offered.items()]
    boxes += [Box(value, True, mark=mark(value)) for value in dict.fromkeys(chosen) if value not in offered]
    return tuple(boxes)


def rights_view(
    read: Sequence[str], write: Sequence[str], max_trust: str, info: Mapping[str, SourceInfo]
) -> RightsView:
    """The rights fields: `read` offers `@all`, `@included` and each source of `info` (the live state's, in its
    order), `write` each writable source; a saved name beyond these stays, ticked and marked."""
    sources = {name: source.trust.value for name, source in info.items()}
    writable = {name: trust for name, trust in sources.items() if info[name].writable}
    return RightsView(
        read=_boxes({ALL: "", INCLUDED: "", **sources}, read, lambda _: "unknown"),
        write=_boxes(writable, write, lambda name: "not_writable" if name in info else "unknown"),
        max_trust=max_trust,
    )


def _user_card(inputs: Inputs, all_groups: Sequence[str], info: Mapping[str, SourceInfo]) -> Card:
    values = {"name": inputs.name, "email": inputs.email, "admin": "1" if inputs.admin else ""}
    return Card(
        what="user",
        name="" if inputs.new else inputs.name,
        at=inputs.at,
        values=values | {"max_trust": inputs.max_trust},
        rights=rights_view(inputs.read, inputs.write, inputs.max_trust, info),
        groups=_boxes(dict.fromkeys(all_groups, ""), inputs.groups, lambda _: "unknown"),
        chips=() if inputs.new else inputs.groups,
    )


def _group_card(inputs: Inputs, members: Sequence[str], info: Mapping[str, SourceInfo]) -> Card:
    return Card(
        what="group",
        name="" if inputs.new else inputs.name,
        at=inputs.at,
        values={"name": inputs.name, "max_trust": inputs.max_trust},
        rights=rights_view(inputs.read, inputs.write, inputs.max_trust, info),
        chips=tuple(members),
    )


def _max_trust(rights: Rights) -> str:
    return rights.max_trust.value if rights.max_trust is not None else ""


def users_page(db: UserDb, info: Mapping[str, SourceInfo], draft: Inputs | None = None) -> UsersPage:
    """The users and groups by name, each with its card, and the cards that add one; `draft`, a refused form's
    inputs, takes the place of the card they came from."""
    users, groups = db.users(), db.groups()
    names = [group.name for group in groups]
    members: dict[str, list[str]] = {}
    for user in users:
        for group in user.groups:
            members.setdefault(group, []).append(user.name)

    def user_inputs(user: User) -> Inputs:
        rights = user.rights
        email = user.email or ""
        max_trust = _max_trust(rights)
        return Inputs("user", False, user.name, email, user.admin, user.groups, rights.read, rights.write, max_trust)

    def group_inputs(group: Group) -> Inputs:
        rights = group.rights
        return Inputs("group", False, group.name, read=rights.read, write=rights.write, max_trust=_max_trust(rights))

    def shown(inputs: Inputs) -> Inputs:
        return draft if draft is not None and draft.at == inputs.at else inputs

    return UsersPage(
        users=[_user_card(shown(user_inputs(user)), names, info) for user in users],
        groups=[_group_card(shown(group_inputs(group)), members.get(group.name, ()), info) for group in groups],
        new_user=_user_card(shown(Inputs("user", True, "")), names, info),
        new_group=_group_card(shown(Inputs("group", True, "")), (), info),
    )


# --- the routes ---


def _page(request: Request, draft: Inputs | None = None, refusal: Refusal | None = None) -> Response:
    """The page; refused, with status 400, the draft's card open with its inputs and the message."""
    state = web_state(request)
    data = users_page(state.db, state.live.current.info, draft)
    refusal = translated(request, refusal)
    if refusal is not None and draft is not None:
        refusal = replace(refusal, at=draft.at)
    forms = {
        at: Form(card.values, refusal if refusal is not None and refusal.at == at else None, at)
        for at, card in data.cards.items()
    }
    return render(
        request,
        "users.html",
        status=200 if refusal is None else 400,
        nav="users",
        page=data,
        forms=forms,
        trusts=[(trust, trust) for trust in TRUSTS],
        open=refusal.at if refusal is not None else request.query_params.get("open", ""),
        saved=request.query_params.get("saved") == "1",
        deleted=request.query_params.get("deleted") == "1",
    )


async def page(request: Request) -> Response:
    return _page(request)


async def _inputs(request: Request, what: What) -> Inputs:
    """The form's fields; a box's values in the order sent, each once."""
    form = await request.form()

    def one(key: str) -> str:
        value = form.get(key)
        return value.strip() if isinstance(value, str) else ""

    def many(key: str) -> tuple[str, ...]:
        return tuple(dict.fromkeys(value for value in form.getlist(key) if isinstance(value, str)))

    return Inputs(
        what=what,
        new=one("new") == "1",
        name=one("name"),
        email=one("email"),
        admin=bool(one("admin")),
        groups=many("groups"),
        read=many("read"),
        write=many("write"),
        max_trust=one("max_trust"),
    )


def _rights(inputs: Inputs) -> Rights:
    if inputs.max_trust and inputs.max_trust not in TRUSTS:
        raise Refused("users.errors.max_trust", "max_trust")
    return Rights(inputs.read, inputs.write, Trust(inputs.max_trust) if inputs.max_trust else None)


async def _save(request: Request, inputs: Inputs, exists: Callable[[str], bool], save: Callable[[], None]) -> Response:
    """Check the name, then `save` (which may raise Refused or DbError) unless the form "New …" names a taken one;
    303 back to the entry's card, or the page refused. A post for an entry that is gone shows a refusal in the card
    "New …"."""
    state = web_state(request)
    draft = replace(inputs, new=inputs.new or not exists(inputs.name))
    try:
        if not valid_name(inputs.name):
            raise Refused("users.errors.name", "name")
        async with state.edit_lock:
            if inputs.new and exists(inputs.name):
                raise Refused(f"users.errors.{inputs.what}_exists", "name", name=inputs.name)
            save()
    except Refused as exc:
        return _page(request, draft, exc.refusal)
    except DbError as exc:  # names users and groups by name only, never a value of the form
        return _page(request, draft, Refusal(str(exc), core=True))
    at = f"{inputs.what}-{inputs.name}"
    return RedirectResponse(f"/users?saved=1&open={at}#{at}", status_code=303)


async def save_user(request: Request) -> Response:
    db = web_state(request).db
    inputs = await _inputs(request, "user")

    def save() -> None:
        user = User(inputs.name, inputs.email or None, inputs.admin, inputs.groups, _rights(inputs))
        db.save_user(user)

    return await _save(request, inputs, lambda name: db.user(name) is not None, save)


async def save_group(request: Request) -> Response:
    db = web_state(request).db
    inputs = await _inputs(request, "group")

    def save() -> None:
        db.save_group(Group(inputs.name, _rights(inputs)))

    return await _save(request, inputs, lambda name: any(group.name == name for group in db.groups()), save)


async def delete_user(request: Request) -> Response:
    """The user goes with its tokens: a client that uses one is refused from its next request."""
    state = web_state(request)
    async with state.edit_lock:
        state.db.delete_user(request.path_params["name"])
    return RedirectResponse("/users?deleted=1", status_code=303)


async def delete_group(request: Request) -> Response:
    """Its users stay, without its rights."""
    state = web_state(request)
    async with state.edit_lock:
        state.db.delete_group(request.path_params["name"])
    return RedirectResponse("/users?deleted=1", status_code=303)


routes = [
    Route("/users", page),
    Route("/users/user", save_user, methods=["POST"]),
    Route("/users/user/{name}/delete", delete_user, methods=["POST"]),
    Route("/users/group", save_group, methods=["POST"]),
    Route("/users/group/{name}/delete", delete_group, methods=["POST"]),
]
