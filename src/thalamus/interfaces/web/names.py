"""What security.py, session.py, language.py, sidebar.py and companion.py need of Thalamus alone; Colliculus has the
same files."""

from typing import NamedTuple

from thalamus.app.instance import HEALTH_NONCE, Instance, health_proof
from thalamus.app.names import APP_NAME
from thalamus.experimental.systemone_proxy import PATH as SYSTEMONE_PATH
from thalamus.interfaces.web.i18n import LANGUAGES, pick_language

# Paths beside /mcp that the guard leaves alone: the System One proxy, a route of the MCP app, checks its own token.
PASSED = frozenset({SYSTEMONE_PATH})


class Companion(NamedTuple):
    key: str  # its switch in [app] of spine.toml, its addresses and its icons here
    title: str
    command: str


COMPANION = Companion("colliculus", "Colliculus", "colli")  # the other app Spine starts

__all__ = [
    "APP_NAME",
    "COMPANION",
    "HEALTH_NONCE",
    "LANGUAGES",
    "PASSED",
    "Companion",
    "Instance",
    "health_proof",
    "pick_language",
]
