"""The GET routes of the page "Sources" (plan 20, §5.2): one per tab (sources_render.TABS). /sources shows the tab
Sources, or sends the first start, which has no connection yet, to the tab Connections.

A tab opens at most one form, named in its address: `?add=<kind>` the form that adds an entry of that kind (on
Connections a table, `wikis`, `hindsight`, `lightrag`; on Sources a source kind, `wiki`, `hindsight`, `lightrag`),
`?open=<anchor>` the form of an entry (connection-<kind>-<name>, source-<name>: an own source's form, else the
override of an included one; on Search & server settings-semantic, settings-search_all). Whatever names no entry opens nothing: the tab is shown as it is."""

from __future__ import annotations

from collections.abc import Mapping

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from thalamus.core.stand import Stand
from thalamus.interfaces.web.forms import Form
from thalamus.interfaces.web.settings_edit import settings_page
from thalamus.interfaces.web.sources import connection_rows
from thalamus.interfaces.web.sources_edit import TABLE, connection_page, override_page, source_page
from thalamus.interfaces.web.sources_render import TABS, OpenForm, Tab, render_tab
from thalamus.interfaces.web.state import web_state


def open_form(stand: Stand, tab: Tab, query: Mapping[str, str]) -> OpenForm | None:
    """The form the address opens on `tab` (see above); None if it names none or no entry."""
    add, at = query.get("add", ""), query.get("open", "")
    page = None
    if tab == "connections":
        if add:
            page, at = connection_page(stand, add, None), "new-connection"
        elif at.startswith("connection-"):
            kind, _, name = at.removeprefix("connection-").partition("-")
            page = connection_page(stand, kind, name)
    elif tab == "sources":
        if add:
            page, at = (source_page(stand, None, add) if add in TABLE else None), "new-source"
        elif at.startswith("source-"):
            name = at.removeprefix("source-")
            page = source_page(stand, name) or override_page(stand, name)
    elif tab == "search" and at.startswith("settings-"):
        page = settings_page(stand, at.removeprefix("settings-"))
    if page is None:
        return None
    return OpenForm(at, page, Form(page["values"], at=at))


async def _tab(request: Request, tab: Tab) -> Response:
    return await render_tab(request, tab, open_form(web_state(request).live.current, tab, request.query_params))


async def sources(request: Request) -> Response:
    if not connection_rows(web_state(request).live.current):
        return RedirectResponse(TABS["connections"], status_code=303)
    return await _tab(request, "sources")


async def connections(request: Request) -> Response:
    return await _tab(request, "connections")


async def search(request: Request) -> Response:
    return await _tab(request, "search")


routes = [
    Route(TABS["sources"], sources),
    Route(TABS["connections"], connections),
    Route(TABS["search"], search),
]
