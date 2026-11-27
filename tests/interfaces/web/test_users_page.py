"""The page "Users & groups": the tables of users and groups in two tabs, each entry's form on a page of its own (a
user's email, admin, groups and own rights; a group's rights), "Add user" and "Add group" above the tables, and the
pages that say what deleting a user or a group costs. The rights offer `@all` ("All sources") and the sources of the
live state; saved names without a source stay ticked and marked until they are unticked (§5.5)."""

import re
from html.parser import HTMLParser

from fakes import FakeSource

from thalamus.core.access import Rights, SourceInfo
from thalamus.core.capability import Capability
from thalamus.core.envelope import Trust
from thalamus.core.userdb import Group, User
from thalamus.interfaces.web.users import Loss, group_losses, read_summary, rights_view

TOML = """\
[server]
port = 8700

[wikis.w]
web_url = "https://g.x/a/w"
forge = "forgejo"

[sources.alpha]
wiki = "w"
purpose = "Alpha."

[sources.notes]
wiki = "w"
purpose = "Notes."
trust = "conversational"
"""

# A ticked box, its trust hint (if any) and its mark: (value, mark).
MARK = re.compile(r'value="(\w+)" checked> \1(?:\s*<span class="hint">\w+</span>)?\s*<span[^>]*data-mark="(\w+)"')


class Writable(FakeSource):
    """A source with a write tool: offered in the boxes of `write`."""

    def capabilities(self) -> list[Capability]:
        async def write(text: str):
            raise NotImplementedError

        write_cap = Capability(f"{self.name}_write", "Write.", f"{self.name}:write", write, timeout=10.0)
        return [*super().capabilities(), write_cap]


def builders():
    def build(name, section, app):
        trust = Trust(section.get("trust", "curated"))
        cls = Writable if name == "alpha" else FakeSource
        return cls(name, trust=trust, purpose=section["purpose"])

    return {"wiki": build}


class _Forms(HTMLParser):
    """The fields of each form of a page by its `data-form`, as a browser sends them: inputs with a value, ticked
    boxes, the chosen option of a select, a textarea's text."""

    def __init__(self):
        super().__init__()
        self.forms: dict[str, dict[str, list[str]]] = {}
        self._form: dict[str, list[str]] | None = None
        self._select: str | None = None
        self._textarea: str | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and "data-form" in a:
            self._form = self.forms.setdefault(a["data-form"], {})
        if self._form is None or "disabled" in a:
            return
        if tag == "input" and "name" in a:
            kind = a.get("type", "text")
            if kind == "checkbox" and "checked" not in a:
                return
            self._form.setdefault(a["name"], []).append(a.get("value") or ("on" if kind == "checkbox" else ""))
        elif tag == "select":
            self._select = a["name"]
        elif tag == "option" and self._select and "selected" in a:
            self._form.setdefault(self._select, []).append(a["value"])
        elif tag == "textarea":
            self._textarea = a["name"]
            self._form.setdefault(self._textarea, []).append("")

    def handle_data(self, data):
        if self._form is not None and self._textarea:
            self._form[self._textarea][-1] += data

    def handle_endtag(self, tag):
        if tag == "form":
            self._form = None
        elif tag == "select":
            self._select = None
        elif tag == "textarea":
            self._textarea = None


def forms_of(page: str) -> dict[str, dict[str, list[str]]]:
    parser = _Forms()
    parser.feed(page)
    return parser.forms


def form_of(page: str, at: str) -> dict[str, list[str]]:
    """The fields of the form `at` (user-<name>, group-<name>, new-user, new-group) as the page fills them in."""
    return forms_of(page)[at]


async def _open(make_web, login):
    state, client = await make_web(toml=TOML, builders=builders())
    await login(client, state)
    return state, client


async def test_first_user_listed_with_all(web, login):
    state, client = web
    await login(client, state)
    page = await client.get("/users/user/me")
    assert page.status_code == 200
    assert 'id="user-me"' in page.text
    me = form_of(page.text, "user-me")
    assert me["name"] == ["me"] and me["read"] == ["@all"] and "admin" not in me
    assert me["max_trust"] == [""]
    new_user = (await client.get("/users/user")).text
    assert "new-user" in forms_of(new_user)
    assert '<button class="btn primary" type="submit">Save</button>' in new_user  # a new entry is saved, as in Spine
    assert "new-group" in forms_of((await client.get("/users/group")).text)
    assert "<title>New group · Users &amp; groups · Thalamus</title>" in (await client.get("/users/group")).text


async def test_rights_offer_sets_sources_and_writable(make_web, login):
    _, client = await _open(make_web, login)
    page = (await client.get("/users/user/me")).text
    assert 'name="read" value="@included"' not in page
    for value in ("@all", "alpha", "notes"):
        assert f'name="read" value="{value}"' in page
    assert 'name="write" value="alpha"' in page and 'name="write" value="notes"' not in page
    assert "conversational" in page
    for trust in Trust:
        assert f'<option value="{trust.value}"' in page


async def test_create_group_and_member(make_web, login, post):
    state, client = await _open(make_web, login)
    r = await post(client, "/users/group", {"name": "team", "read": ["alpha"], "max_trust": "", "new": "1"})
    assert r.status_code == 303 and r.headers["location"] == "/users/groups?saved=1#group-team"
    assert state.db.groups() == [Group("team", Rights(read=("alpha",)))]
    r = await post(client, "/users/group", {"name": "team", "new": "1"})
    assert r.status_code == 400 and "A group named team already exists." in r.text
    r = await post(client, "/users/user", {"name": "anna", "email": "a@x.org", "groups": ["team"], "new": "1"})
    assert r.status_code == 303
    anna = state.db.user("anna")
    assert anna.groups == ("team",) and anna.email == "a@x.org" and anna.rights == Rights()
    assert form_of((await client.get("/users/user/anna")).text, "user-anna")["groups"] == ["team"]
    assert form_of((await client.get("/users/group/team")).text, "group-team")["read"] == ["alpha"]


async def test_save_user_rights_admin_and_max_trust(make_web, login, post):
    state, client = await _open(make_web, login)
    form = {"name": "me", "admin": "1", "read": ["alpha", "notes"], "write": ["alpha"], "max_trust": "selected"}
    r = await post(client, "/users/user", form)
    assert r.status_code == 303 and r.headers["location"] == "/users?saved=1#user-me"
    me = state.db.user("me")
    assert me.admin and me.email is None
    assert me.rights == Rights(("alpha", "notes"), ("alpha",), Trust.SELECTED)
    page = await client.get(r.headers["location"])
    assert "takes effect with the next request" in page.text
    shown = form_of((await client.get("/users/user/me")).text, "user-me")
    assert shown["read"] == ["alpha", "notes"] and shown["write"] == ["alpha"]
    assert shown["max_trust"] == ["selected"] and shown["admin"] == ["1"]


async def test_unknown_right_marked_and_kept(make_web, login, post):
    state, client = await _open(make_web, login)
    state.db.save_user(User("anna", rights=Rights(read=("team_old",), write=("notes", "gone"))))
    page = (await client.get("/users/user/anna")).text
    marks = re.findall(MARK, page)
    assert ("team_old", "unknown") in marks and ("gone", "unknown") in marks
    assert ("notes", "not_writable") in marks  # a saved write on a source without a write tool
    r = await post(client, "/users/user", form_of(page, "user-anna"))  # sent unchanged
    assert r.status_code == 303
    assert state.db.user("anna").rights == Rights(read=("team_old",), write=("notes", "gone"))
    unticked = form_of(page, "user-anna") | {"read": [], "write": []}
    await post(client, "/users/user", unticked)
    assert state.db.user("anna").rights == Rights()
    assert "team_old" not in (await client.get("/users/user/anna")).text


def test_rights_view_marks_unknown_and_not_writable():
    info = {
        "alpha": SourceInfo(Trust.CURATED, writable=True),
        "notes": SourceInfo(Trust.CONVERSATIONAL, writable=False),
    }
    view = rights_view(("@all", "old"), ("notes", "old_wiki"), "external", info)
    assert [(b.value, b.checked, b.mark) for b in view.read] == [
        ("@all", True, ""),
        ("alpha", False, ""),
        ("notes", False, ""),
        ("old", True, "unknown"),
    ]
    assert [b.trust for b in view.read][1:3] == ["curated", "conversational"]
    assert [(b.value, b.checked, b.mark) for b in view.write] == [
        ("alpha", False, ""),
        ("notes", True, "not_writable"),
        ("old_wiki", True, "unknown"),
    ]
    assert view.max_trust == "external"


async def test_invalid_name_refused(make_web, login, post):
    state, client = await _open(make_web, login)
    r = await post(client, "/users/user", {"name": "Anna", "email": "a@x.org", "read": ["alpha"], "new": "1"})
    assert r.status_code == 400
    assert "lowercase letters" in r.text and 'id="new-user_error"' in r.text
    new = form_of(r.text, "new-user")
    assert new["name"] == ["Anna"] and new["email"] == ["a@x.org"] and new["read"] == ["alpha"]
    assert [user.name for user in state.db.users()] == ["me"]
    r = await post(client, "/users/group", {"name": "Team", "new": "1"})
    assert r.status_code == 400 and 'id="new-group_error"' in r.text and state.db.groups() == []


async def test_new_user_does_not_replace_one(make_web, login, post):
    state, client = await _open(make_web, login)
    r = await post(client, "/users/user", {"name": "me", "new": "1"})
    assert r.status_code == 400 and "already exists" in r.text
    assert state.db.user("me").rights.read == ("@all",)


async def test_refused_rights_and_groups(make_web, login, post):
    state, client = await _open(make_web, login)
    r = await post(client, "/users/user", {"name": "me", "read": ["@all"], "max_trust": "best"})
    assert r.status_code == 400 and 'id="user-me_error"' in r.text
    assert form_of(r.text, "user-me")["read"] == ["@all"]  # the card shows the inputs again
    r = await post(client, "/users/user", {"name": "me", "groups": ["nope"]})
    assert r.status_code == 400 and "unknown group" in r.text
    assert form_of(r.text, "user-me")["groups"] == ["nope"]  # ticked, so it can be unticked
    r = await post(client, "/users/user", {"name": "me", "write": ["@all"]})
    assert r.status_code == 400 and "no groups" in r.text
    assert state.db.user("me").rights == Rights(read=("@all",))


async def test_delete_group_keeps_users(make_web, login, post):
    state, client = await _open(make_web, login)
    state.db.save_group(Group("team", Rights(read=("alpha",))))
    state.db.save_user(User("anna", groups=("team",)))
    r = await post(client, "/users/group/team/delete")
    assert r.status_code == 303 and r.headers["location"] == "/users/groups?deleted=1"
    assert state.db.groups() == [] and state.db.user("anna").groups == ()


async def test_delete_user_with_its_tokens(make_web, login, post):
    state, client = await _open(make_web, login)
    state.db.save_user(User("anna"))
    state.db.add_token("anna", "laptop", "claude_code", None)
    r = await post(client, "/users/user/anna/delete")
    assert r.status_code == 303 and state.db.user("anna") is None and state.db.tokens() == []
    assert "Deleted." in (await client.get(r.headers["location"])).text


async def test_page_in_german(make_web, login):
    _, client = await _open(make_web, login)
    page = (await client.get("/users", headers={"Accept-Language": "de"})).text
    assert "Nutzer hinzufügen" in page and "Liest" in page
    assert "Gruppe hinzufügen" in (await client.get("/users/groups", headers={"Accept-Language": "de"})).text


async def test_rights_warning_follows_saved_rights(make_web, login, post):
    state, client = await _open(make_web, login)
    state.db.save_user(User("anna", rights=Rights(read=("notes", "ghost"))))
    state.db.add_token("anna", "laptop", "claude_code", None)  # rights warnings concern the token holders
    warning = "rights of &#39;anna&#39; name sources that are missing or not writable: ghost"
    assert warning in (await client.get("/sources")).text  # no reload: the page asks the rights as they are now
    form = form_of((await client.get("/users/user/anna")).text, "user-anna") | {"read": ["notes"]}
    assert (await post(client, "/users/user", form)).status_code == 303
    assert state.db.user("anna").rights == Rights(read=("notes",))
    assert "ghost" not in (await client.get("/sources")).text


# --- plan 20: tabs, tables with a filter, one open form ---


def _tr(page: str, attr: str, name: str) -> str:
    """The table row of the user (attr "data-user") or group ("data-group") `name`."""
    match = re.search(rf'<tr {attr}="{name}"[^>]*>(.*?)</tr>', page, re.DOTALL)
    assert match, name
    return match.group(1)


def _cells(row: str) -> list[str]:
    return [re.sub(r"<[^>]+>", "", cell).strip() for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.DOTALL)]


async def test_users_table_columns(make_web, login):
    state, client = await _open(make_web, login)
    state.db.save_user(User("anna", "a@x.org", groups=(), rights=Rights(read=("alpha",))))
    state.db.add_token("anna", "laptop", "claude_code", None)
    page = (await client.get("/users")).text
    assert '<details class="fold"' not in page and "data-form=" not in page  # no form open
    assert _cells(_tr(page, "data-user", "anna"))[:7] == ["anna", "a@x.org", "", "1", "0", "", "1"]
    assert 'href="/users/user/anna">Edit</a>' in _tr(page, "data-user", "anna")
    assert 'href="/users" aria-current="page"' in page and 'href="/users/groups"' in page


async def test_filter_by_group(make_web, login):
    state, client = await _open(make_web, login)
    state.db.save_group(Group("ops", Rights()))
    state.db.save_user(User("anna", groups=("ops",)))
    state.db.save_user(User("bert"))
    page = (await client.get("/users?q=OPS")).text
    assert 'data-user="anna"' in page and 'data-user="bert"' not in page and 'data-user="me"' not in page
    assert 'name="q" value="OPS"' in page
    assert 'hx-push-url="true"' in page  # the live filter keeps its address: a reload shows the same rows
    assert 'hx-select-oob="#users-reset"' in page  # the live filter swaps "No filter" with the table
    assert '<span id="users-reset"><a class="btn plain" href="/users">No filter</a></span>' in page
    assert '<span id="users-reset"></span>' in (await client.get("/users")).text  # no filter, no "No filter"


async def test_filter_without_match_keeps_the_table_id(make_web, login):
    """The live filter swaps #users-table: a search that matches no one must still answer with it."""
    _, client = await _open(make_web, login)
    page = (await client.get("/users?q=zzz")).text
    assert 'id="users-table"' in page and "No user matches the filter." in page


async def test_unknown_entry_is_404(make_web, login):
    state, client = await _open(make_web, login)
    for address in ("/users/user/nope", "/users/group/nope", "/users/user/nope/delete", "/users/group/nope/delete"):
        assert (await client.get(address)).status_code == 404, address


async def test_refused_user_keeps_filter(make_web, login, post):
    state, client = await _open(make_web, login)
    r = await post(client, "/users/user", {"name": "", "new": "1", "q": "ops"})
    assert r.status_code == 400 and list(forms_of(r.text)) == ["new-user"]
    assert 'name="q" value="ops"' in r.text and 'role="alert"' in r.text


async def test_read_column_all(make_web, login, post):
    state, client = await _open(make_web, login)
    r = await post(client, "/users/user", {"name": "me", "read": ["@all", "alpha"]})
    assert r.status_code == 303 and r.headers["location"] == "/users?saved=1#user-me"
    assert state.db.user("me").rights.read == ("@all", "alpha")
    page = (await client.get("/users", headers={"Accept-Language": "de"})).text
    assert _cells(_tr(page, "data-user", "me"))[3] == "alle"


async def test_read_column_counts_group_rights(make_web, login):
    state, client = await _open(make_web, login)
    state.db.save_group(Group("team", Rights(read=("alpha", "ghost"))))
    state.db.save_user(User("anna", groups=("team",)))
    row = _tr((await client.get("/users")).text, "data-user", "anna")
    assert _cells(row)[3].startswith("1") and 'title="alpha"' in row and "unknown" in row


async def test_writes_column_counts_own_and_group_rights(make_web, login):
    """A user's tokens write what it and its groups may write, as the groups' column shows for a group."""
    state, client = await _open(make_web, login)
    state.db.save_group(Group("team", Rights(write=("alpha",))))
    state.db.save_user(User("anna", groups=("team",)))
    state.db.save_user(User("bert", rights=Rights(write=("alpha", "notes"))))  # notes cannot be written
    page = (await client.get("/users")).text
    for name in ("anna", "bert"):
        row = _tr(page, "data-user", name)
        assert _cells(row)[4] == "1" and '<span title="alpha">1</span>' in row
    assert _cells(_tr(page, "data-user", "me"))[4] == "0"


async def test_groups_tab(make_web, login):
    state, client = await _open(make_web, login)
    state.db.save_group(Group("team", Rights(read=("alpha",), write=("alpha",))))
    state.db.save_user(User("anna", groups=("team",)))
    page = (await client.get("/users/groups")).text
    assert _cells(_tr(page, "data-group", "team"))[:4] == ["team", "1", "1", "1"]
    assert 'title="anna"' in _tr(page, "data-group", "team") and 'href="/users/groups" aria-current="page"' in page
    assert _tr(page, "data-group", "team").count('title="alpha"') == 2  # Reads and Writes name their sources
    assert "data-user=" not in page


async def test_new_user_fields_in_one_row(make_web, login):
    state, client = await _open(make_web, login)
    page = (await client.get("/users/user")).text
    assert list(forms_of(page)) == ["new-user"]
    assert '<label class="field">Email' in page  # not "field grow": name, email and admin share a row
    assert 'href="/users">Cancel</a>' in page


async def test_all_sources_box_first_in_words(make_web, login):
    state, client = await _open(make_web, login)
    page = (await client.get("/users/user/me", headers={"Accept-Language": "de"})).text
    boxes = re.findall(r'name="read" value="([^"]+)"', page)
    assert boxes[0] == "@all" and "Alle Quellen" in page and 'class="all-hint"' in page


async def test_user_page_posts_and_leads_to_delete(make_web, login, post):
    state, client = await _open(make_web, login)
    page = (await client.get("/users/user/me")).text
    assert 'action="/users/user" data-form="user-me"' in page and 'href="/users/user/me/delete">Delete user</a>' in page
    assert "/delete" not in page.split('href="/users/user/me/delete"')[1]  # no form deletes at once
    assert '<a href="/users">Users &amp; groups</a>' in page  # the crumb
    r = await post(client, "/users/group", {"name": "", "new": "1"})
    assert r.status_code == 400 and 'action="/users/group" data-form="new-group"' in r.text
    assert "/delete" not in r.text  # a new entry has nothing to delete


async def test_reads_column_ignores_write_problems(make_web, login):
    state, client = await _open(make_web, login)
    state.db.save_group(Group("team", Rights(read=("alpha",), write=("notes",))))  # notes cannot be written
    row = _tr((await client.get("/users/groups")).text, "data-group", "team")
    assert _cells(row)[2] == "1"  # what it reads is fine: no "unknown" under Reads


def test_read_summary_all_without_sources():
    """At the first start there is no source yet: @all still reads "all", not "0"."""
    assert read_summary([Rights(read=("@all",))], {}).all
    assert not read_summary([Rights()], {}).all


async def test_tabs_stand_under_the_title_above_notes(make_web, login):
    state, client = await _open(make_web, login)
    page = (await client.get("/users?saved=1")).text
    assert page.index('class="tabs"') < page.index('role="status"')


async def test_edit_keeps_the_filter(make_web, login, post):
    state, client = await _open(make_web, login)
    state.db.save_user(User("anna", groups=()))
    row = _tr((await client.get("/users?q=an")).text, "data-user", "anna")
    assert 'href="/users/user/anna?q=an">Edit</a>' in row
    page = (await client.get("/users/user/anna?q=an")).text
    assert 'href="/users?q=an">Cancel</a>' in page and form_of(page, "user-anna")["q"] == ["an"]
    assert '<a href="/users?q=an">Users &amp; groups</a>' in page


# --- D10: deleting a user or a group goes through a page that says what it costs ---


async def test_delete_user_page_lists_its_tokens(make_web, login, post):
    state, client = await _open(make_web, login)
    state.db.save_user(User("anna"))
    state.db.add_token("anna", "laptop", "claude_code", None)
    state.db.add_token("anna", "desk", "claude_desktop", 40.0)
    page = (await client.get("/users/user/anna/delete")).text
    assert re.findall(r'data-token="(\w+)"', page) == ["desk", "laptop"] and "Claude Desktop" in page
    assert "Agents that use these tokens lose access at once" in page
    assert '<form method="post" action="/users/user/anna/delete"><button class="btn primary" type="submit">' in page
    assert "Delete permanently</button>" in page and 'href="/users/user/anna">Cancel</a>' in page
    assert state.db.user("anna") is not None  # only the POST deletes
    german = (await client.get("/users/user/me/delete", headers={"Accept-Language": "de"})).text
    assert "me hat keine Tokens." in german and "Endgültig löschen" in german and ">Abbrechen</a>" in german
    assert "verlieren sofort den Zugang" not in german and "<title>Nutzer me löschen? · " in german


def test_group_losses_with_and_without_the_group():
    info = {
        "alpha": SourceInfo(Trust.CURATED, writable=True),
        "notes": SourceInfo(Trust.CONVERSATIONAL, writable=False),
    }
    team, ops = Group("team", Rights(read=("notes",), write=("alpha",))), Group("ops", Rights(read=("notes",)))

    class Db:
        def groups(self):
            return [ops, team, Group("empty", Rights(read=("ghost",)))]

        def users(self):
            return [
                User("anna", groups=("team",)),  # loses everything the group gives
                User("bert", groups=("team", "ops"), rights=Rights(read=("alpha",))),  # notes through ops
                User("cora", groups=("team",), rights=Rights(write=("alpha",), read=("@all",))),  # has it all
                User("dan", groups=("empty",)),
            ]

    assert group_losses(Db(), info, "team") == [
        Loss("anna", ("alpha", "notes"), ("alpha",), True),
        Loss("bert", (), ("alpha",), True),
        Loss("cora", (), (), True),
    ]
    assert group_losses(Db(), info, "empty") == [Loss("dan", (), (), False)]


async def test_delete_group_page_lists_what_each_member_loses(make_web, login, post):
    state, client = await _open(make_web, login)
    state.db.save_group(Group("team", Rights(read=("notes",), write=("alpha",))))
    state.db.save_user(User("anna", groups=("team",)))
    state.db.save_user(User("cora", groups=("team",), rights=Rights(read=("notes",), write=("alpha",))))
    page = (await client.get("/users/group/team/delete")).text
    assert "loses reading alpha, notes; writing alpha" in page
    assert "loses nothing (has these rights itself or through another group)" in page
    assert '<form method="post" action="/users/group/team/delete">' in page
    assert 'href="/users/group/team">Cancel</a>' in page
    german = (await client.get("/users/group/team/delete", headers={"Accept-Language": "de"})).text
    assert "verliert Lesen von alpha, notes; Schreiben in alpha" in german and "Endgültig löschen" in german
    state.db.save_group(Group("empty"))
    assert "No user is in this group." in (await client.get("/users/group/empty/delete")).text
    assert state.db.user("anna").groups == ("team",)  # only the POST deletes
    page = (await client.get("/users/group/team")).text
    assert 'href="/users/group/team/delete">Delete group</a>' in page


async def test_save_and_delete_page_keep_the_filter(make_web, login, post):
    state, client = await _open(make_web, login)
    state.db.save_user(User("anna"))
    form = form_of((await client.get("/users/user/anna?q=an")).text, "user-anna")
    r = await post(client, "/users/user", form)
    assert r.status_code == 303 and r.headers["location"] == "/users?q=an&saved=1#user-anna"
    page = (await client.get("/users/user/anna?q=an")).text
    assert 'href="/users/user/anna/delete?q=an">Delete user</a>' in page
    page = (await client.get("/users/user/anna/delete?q=an")).text
    assert 'href="/users/user/anna?q=an">Cancel</a>' in page
    r = await post(client, "/users/group", {"name": "team", "new": "1", "q": "an"})
    assert r.headers["location"] == "/users/groups?saved=1#group-team"  # only Users has a filter
