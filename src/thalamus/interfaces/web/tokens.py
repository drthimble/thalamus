"""The page "Access" (GET /access): the tokens of the users and how to connect a client. Filled in by plan 16, task
10."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from thalamus.interfaces.web.render import render


async def page(request: Request) -> Response:
    return render(request, "tokens.html", nav="tokens")


routes = [Route("/access", page)]
