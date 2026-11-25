"""The page "Log" (GET /log): the latest calls of the call log. Filled in by plan 16, task 12."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from thalamus.interfaces.web.render import render


async def page(request: Request) -> Response:
    return render(request, "log.html", nav="log")


routes = [Route("/log", page)]
