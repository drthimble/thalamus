"""The page "Users & groups" in two tabs (plan 20, §5.4): GET /users the table of users (name, email, groups, what they
read and write, admin, tokens) with a filter (`?q=`), GET /users/groups the table of groups (name, members, what they
read, what they write). Each entry has a page of its own with its form: GET /users/user/<name> and /users/group/<name>
("Edit" in its row, which passes the filter on, `?q=`, so "Cancel" and the crumb return to it), a new one GET
/users/user and /users/group ("Add user", "Add group"); a name that names nothing is 404. A user has an email
(optional, for a later OAuth), `admin` (no effect locally, meant for the container), its groups and its own rights; a
group has rights; an existing user's page also lists its tokens (tokens.token_rows), each with "Delete", and links to
Access, where new ones are made. A name is fixed: renaming is deleting and creating anew.

The rights (rights_view) offer a box for `@all` ("All sources") and each source of the live state in `read`, one for
each writable source in `write`, and `max_trust`. A saved name without such a source stays ticked and marked until it is
unticked (spec §5.5: it works again once the source is back), so an unchanged save keeps it.

"What they read" is the rights in effect: the user's own and those of its groups, resolved against the live state
(read_summary): "all", or the number of sources with their names in the title, and "unknown" when a saved name
names no source.

POST /users/user and /users/group create or replace an entry (the field `new` refuses to replace one); then 303 back
to the entry's row on its tab. A refused form comes back with status 400: its page with its inputs, the message and
the filter it was sent with (`q`). Deleting always goes through a page that says what it costs (GET
/users/user/<name>/delete: the user's tokens, which lose access at once; GET /users/group/<name>/delete: per member
what it loses, group_losses), whose "Delete permanently" posts to the same address (a user's tokens go with it, a
group's users stay); then 303 back to the tab. The MCP server reads the database on every request, so a change takes
effect with the next request.

As on the other pages, the data comes from functions without a request (rights_view, user_rows, group_rows,
entry_card, group_losses); the routes check, save and render."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal
from urllib.parse import urlencode

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from thalamus.core.access import Rights, SourceInfo, resolve_rights
from thalamus.core.config import ALL, valid_name
from thalamus.core.envelope import Trust
from thalamus.core.userdb import DbError, Group, User, UserDb
from thalamus.interfaces.web.forms import Form, Refusal, Refused, translated
from thalamus.interfaces.web.render import render
from thalamus.interfaces.web.state import web_state
from thalamus.interfaces.web.tokens import token_rows

What = Literal["user", "group"]
Tab = Literal["users", "groups"]
TABS: dict[Tab, str] = {"users": "/users", "groups": "/users/groups"}
TAB_OF: dict[What, Tab] = {"user": "users", "group": "groups"}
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
    new: bool  # from the form of "Add user"/"Add group": refused if the name is taken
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
    """The form of a user or group, or of a new one (name ""): the form's text values (name, email, admin "1"/"",
    max_trust), the boxes of a user's groups and the rights."""

    what: What
    name: str
    at: str
    values: dict[str, str]
    rights: RightsView
    groups: tuple[Box, ...] = ()


@dataclass(frozen=True)
class ReadSummary:
    """What a user or group reads in effect: every source (`all`), else these `names`; `unknown` while a read right
    names no source."""

    all: bool
    names: tuple[str, ...]
    unknown: bool


@dataclass(frozen=True)
class UserRow:
    name: str
    email: str
    groups: tuple[str, ...]
    reads: ReadSummary
    writes: tuple[str, ...]  # the sources its tokens may write: its own write rights and its groups'
    admin: bool
    tokens: int


@dataclass(frozen=True)
class Loss:
    """What a member loses with its group: the sources it reads and writes no longer (sorted); `granted` whether the
    group gives any right at all (it may lose nothing since it has them itself)."""

    user: str
    read: tuple[str, ...]
    write: tuple[str, ...]
    granted: bool


@dataclass(frozen=True)
class GroupRow:
    name: str
    members: tuple[str, ...]
    reads: ReadSummary
    writes: tuple[str, ...]  # the sources it may write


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
    """The rights fields: `read` offers `@all` and each source of `info` (the live state's, in its
    order), `write` each writable source; a saved name beyond these stays, ticked and marked."""
    sources = {name: source.trust.value for name, source in info.items()}
    writable = {name: trust for name, trust in sources.items() if info[name].writable}
    return RightsView(
        read=_boxes({ALL: "", **sources}, read, lambda _: "unknown"),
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
    )


def _group_card(inputs: Inputs, info: Mapping[str, SourceInfo]) -> Card:
    return Card(
        what="group",
        name="" if inputs.new else inputs.name,
        at=inputs.at,
        values={"name": inputs.name, "max_trust": inputs.max_trust},
        rights=rights_view(inputs.read, inputs.write, inputs.max_trust, info),
    )


def _max_trust(rights: Rights) -> str:
    return rights.max_trust.value if rights.max_trust is not None else ""


def read_summary(bundles: Sequence[Rights], info: Mapping[str, SourceInfo]) -> ReadSummary:
    """What `bundles` read in effect; `unknown` only for a read entry that names no source (a write right that cannot
    write is no reading problem)."""
    grant = resolve_rights(bundles, info)
    unknown = any(entry != ALL and entry not in info for bundle in bundles for entry in bundle.read)
    reads_all = grant.read == set(info) if info else any(ALL in bundle.read for bundle in bundles)
    return ReadSummary(reads_all, tuple(sorted(grant.read)), unknown)


def _matches(user: User, q: str) -> bool:
    """Whether `q` (any case) is part of the user's name, email or one of its groups."""
    q = q.casefold()
    return any(q in text.casefold() for text in (user.name, user.email or "", *user.groups))


def user_rows(db: UserDb, info: Mapping[str, SourceInfo], q: str = "") -> list[UserRow]:
    """The users by name that `q` matches (all without one), with what they read and write in effect and their
    tokens."""
    groups = {group.name: group.rights for group in db.groups()}
    tokens = Counter(row.user for row in db.tokens())

    def row(user: User) -> UserRow:
        bundles = [user.rights, *(groups[name] for name in user.groups if name in groups)]
        writes = tuple(sorted(resolve_rights(bundles, info).write))
        return UserRow(
            user.name, user.email or "", user.groups, read_summary(bundles, info), writes, user.admin, tokens[user.name]
        )

    return [row(user) for user in db.users() if not q or _matches(user, q)]


def group_rows(db: UserDb, info: Mapping[str, SourceInfo]) -> list[GroupRow]:
    """The groups by name with their members, what they read and the sources they may write."""
    members: dict[str, list[str]] = {}
    for user in db.users():
        for group in user.groups:
            members.setdefault(group, []).append(user.name)
    return [
        GroupRow(
            group.name,
            tuple(members.get(group.name, ())),
            read_summary([group.rights], info),
            tuple(sorted(resolve_rights([group.rights], info).write)),
        )
        for group in db.groups()
    ]


def _user_inputs(user: User) -> Inputs:
    rights = user.rights
    email = user.email or ""
    return Inputs(
        "user", False, user.name, email, user.admin, user.groups, rights.read, rights.write, _max_trust(rights)
    )


def _group_inputs(group: Group) -> Inputs:
    rights = group.rights
    return Inputs("group", False, group.name, read=rights.read, write=rights.write, max_trust=_max_trust(rights))


def _group(db: UserDb, name: str) -> Group | None:
    return next((group for group in db.groups() if group.name == name), None)


def entry_card(db: UserDb, info: Mapping[str, SourceInfo], inputs: Inputs) -> Card:
    """The form of `inputs`: an entry as it is, a new one, or a refused form's inputs."""
    if inputs.what == "user":
        return _user_card(inputs, [group.name for group in db.groups()], info)
    return _group_card(inputs, info)


def entry_inputs(db: UserDb, what: What, name: str) -> Inputs | None:
    """The user or group `name` as its form shows it; None if there is none."""
    if what == "user":
        user = db.user(name)
        return _user_inputs(user) if user is not None else None
    group = _group(db, name)
    return _group_inputs(group) if group is not None else None


def group_losses(db: UserDb, info: Mapping[str, SourceInfo], name: str) -> list[Loss]:
    """Per member of the group `name` (by name) what it reads and writes in effect with the group but not without it."""
    groups = {group.name: group.rights for group in db.groups()}
    granted = name in groups and bool(resolve_rights([groups[name]], info).read)
    losses = []
    for user in db.users():
        if name not in user.groups:
            continue
        others = [groups[group] for group in user.groups if group in groups and group != name]
        before = resolve_rights([user.rights, *others, groups.get(name, Rights())], info)
        after = resolve_rights([user.rights, *others], info)
        read, write = sorted(before.read - after.read), sorted(before.write - after.write)
        losses.append(Loss(user.name, tuple(read), tuple(write), granted))
    return losses


# --- the routes ---


def _q(request: Request) -> str:
    return request.query_params.get("q", "")


def _page(request: Request, tab: Tab) -> Response:
    """The tab `tab`: its table, the filter `q` on Users."""
    state = web_state(request)
    db, info = state.db, state.live.current.info
    q = _q(request)
    return render(
        request,
        "users.html",
        nav="users",
        tab=tab,
        tab_urls=TABS,
        users=user_rows(db, info, q) if tab == "users" else [],
        groups=group_rows(db, info) if tab == "groups" else [],
        q=q,
        saved=request.query_params.get("saved") == "1",
        deleted=request.query_params.get("deleted") == "1",
    )


async def page(request: Request) -> Response:
    return _page(request, "users")


async def groups_page(request: Request) -> Response:
    return _page(request, "groups")


def _back(what: What, q: str) -> str:
    """The tab of a user or group, with the filter `q` (only Users has one)."""
    return TABS[TAB_OF[what]] + (f"?{urlencode({'q': q})}" if q and what == "user" else "")


def _entry_page(request: Request, inputs: Inputs, refusal: Refusal | None = None, q: str = "") -> Response:
    """The page of a user or group (or of a new one) with its form; refused, with status 400, the inputs, the message
    and the filter `q` it was sent with."""
    state = web_state(request)
    card = entry_card(state.db, state.live.current.info, inputs)
    refusal = translated(request, refusal)
    if refusal is not None:
        refusal = replace(refusal, at=card.at)
    return render(
        request,
        "users_entry.html",
        status=200 if refusal is None else 400,
        nav="users",
        card=card,
        form=Form(card.values, refusal, card.at),
        q=q,
        back=_back(inputs.what, q),
        trusts=[(trust, trust) for trust in TRUSTS],
        tokens=token_rows(state.db, inputs.name) if inputs.what == "user" and not inputs.new else [],
        deleted=request.query_params.get("deleted") == "1",
    )


def _found(inputs: Inputs | None) -> Inputs:
    if inputs is None:
        raise HTTPException(404)
    return inputs


async def new_user(request: Request) -> Response:
    return _entry_page(request, Inputs("user", True, ""), q=_q(request))


async def new_group(request: Request) -> Response:
    return _entry_page(request, Inputs("group", True, ""), q=_q(request))


async def user_page(request: Request) -> Response:
    inputs = _found(entry_inputs(web_state(request).db, "user", request.path_params["name"]))
    return _entry_page(request, inputs, q=_q(request))


async def group_page(request: Request) -> Response:
    inputs = _found(entry_inputs(web_state(request).db, "group", request.path_params["name"]))
    return _entry_page(request, inputs, q=_q(request))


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
    303 back to the entry's row on its tab (the filter `q` kept), or the form's page refused. A post for an entry
    that is gone shows a refusal in the form "New …"."""
    state = web_state(request)
    q = (await request.form()).get("q")
    q = q if isinstance(q, str) else ""
    draft = replace(inputs, new=inputs.new or not exists(inputs.name))
    try:
        if not valid_name(inputs.name):
            raise Refused("users.errors.name", "name")
        async with state.edit_lock:
            if inputs.new and exists(inputs.name):
                raise Refused(f"users.errors.{inputs.what}_exists", "name", name=inputs.name)
            save()
    except Refused as exc:
        return _entry_page(request, draft, exc.refusal, q)
    except DbError as exc:  # names users and groups by name only, never a value of the form
        return _entry_page(request, draft, Refusal(str(exc), core=True), q)
    back = _back(inputs.what, q)
    return RedirectResponse(f"{back}{'&' if '?' in back else '?'}saved=1#{inputs.what}-{inputs.name}", status_code=303)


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

    return await _save(request, inputs, lambda name: _group(db, name) is not None, save)


async def confirm_delete_user(request: Request) -> Response:
    """What deleting the user costs: its tokens by name, which lose access at once."""
    db = web_state(request).db
    name = _found(entry_inputs(db, "user", request.path_params["name"])).name
    tokens = [row for row in db.tokens() if row.user == name]
    return render(
        request, "users_delete.html", nav="users", what="user", name=name, tokens=tokens, losses=[], q=_q(request)
    )


async def confirm_delete_group(request: Request) -> Response:
    """What deleting the group costs: per member what it reads and writes no longer."""
    state = web_state(request)
    name = _found(entry_inputs(state.db, "group", request.path_params["name"])).name
    losses = group_losses(state.db, state.live.current.info, name)
    return render(request, "users_delete.html", nav="users", what="group", name=name, tokens=[], losses=losses, q="")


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
    return RedirectResponse("/users/groups?deleted=1", status_code=303)


routes = [
    Route("/users", page),
    Route("/users/groups", groups_page),
    Route("/users/user", new_user),
    Route("/users/user", save_user, methods=["POST"]),
    Route("/users/user/{name}", user_page),
    Route("/users/user/{name}/delete", confirm_delete_user),
    Route("/users/user/{name}/delete", delete_user, methods=["POST"]),
    Route("/users/group", new_group),
    Route("/users/group", save_group, methods=["POST"]),
    Route("/users/group/{name}", group_page),
    Route("/users/group/{name}/delete", confirm_delete_group),
    Route("/users/group/{name}/delete", delete_group, methods=["POST"]),
]
