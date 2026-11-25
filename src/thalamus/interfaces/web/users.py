"""The page "Users & groups" (GET /users): the users and groups and their rights. Filled in by plan 16, task 11."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from thalamus.interfaces.web.render import render


async def page(request: Request) -> Response:
    return render(request, "users.html", nav="users")


routes = [Route("/users", page)]
