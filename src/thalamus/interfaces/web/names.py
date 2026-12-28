"""What security.py, session.py, language.py and sidebar.py need of Thalamus alone; Colliculus has the same files."""

from thalamus.app.instance import HEALTH_NONCE, Instance, health_proof
from thalamus.app.names import APP_NAME
from thalamus.experimental.systemone_proxy import PATH as SYSTEMONE_PATH
from thalamus.interfaces.web.i18n import LANGUAGES, pick_language

# Paths beside /mcp that the guard leaves alone: the System One proxy, a route of the MCP app, checks its own token.
PASSED = frozenset({SYSTEMONE_PATH})

__all__ = [
    "APP_NAME",
    "HEALTH_NONCE",
    "LANGUAGES",
    "PASSED",
    "Instance",
    "health_proof",
    "pick_language",
]
