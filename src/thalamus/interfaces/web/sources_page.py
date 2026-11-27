"""The GET routes of the page "Sources" (plan 20, §5.2): one per tab (sources_render.TABS), each with the forms of its
entries folded (sources_edit.tab_forms, settings_edit.settings_forms). /sources shows the tab Sources, or sends the
first start, which has no connection yet, to the tab Connections."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from thalamus.interfaces.web.settings_edit import settings_forms
from thalamus.interfaces.web.sources import connection_rows
from thalamus.interfaces.web.sources_edit import tab_forms
from thalamus.interfaces.web.sources_render import TABS, Tab, render_tab
from thalamus.interfaces.web.state import web_state


async def _tab(request: Request, tab: Tab) -> Response:
    stand = web_state(request).live.current
    return await render_tab(request, tab, settings_forms(stand) if tab == "search" else tab_forms(stand, tab))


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
