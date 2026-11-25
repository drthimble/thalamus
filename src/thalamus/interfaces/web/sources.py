"""The page "Sources" (GET /sources): the sources of the live state and their connections. Filled in by plan 16,
tasks 8 and 9."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from thalamus.interfaces.web.render import render


async def page(request: Request) -> Response:
    return render(request, "sources.html", nav="sources")


routes = [Route("/sources", page)]
