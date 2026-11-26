"""The GET routes of the page "Sources" (plan 20, §5.2): one per tab (sources_render.TABS). /sources shows the tab
Sources, or sends the first start, which has no connection yet, to the tab Connections."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from thalamus.interfaces.web.sources import connection_rows
from thalamus.interfaces.web.sources_render import TABS, Tab, render_tab
from thalamus.interfaces.web.state import web_state


async def _tab(request: Request, tab: Tab) -> Response:
    return await render_tab(request, tab)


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
