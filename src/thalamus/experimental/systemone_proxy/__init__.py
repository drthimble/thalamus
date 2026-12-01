"""Experimental: a System One proxy for a decision model behind Hindsight (docs/experimental/systemone-proxy.md).

Hindsight posts its decision questions to `<base_url>/v1/systemone`; with base_url `http://<thalamus>/experimental`
they reach PATH. The proxy rewrites the questions for a model that does not read Hindsight's object `instructions`,
splits requests above a question limit and forwards them to the configured upstream with its own token. A prototype:
it may change or be removed."""

from __future__ import annotations

import logging

import httpx2
from fastmcp import FastMCP

from thalamus.core.config import AppConfig, ConfigError

PATH = "/experimental/v1/systemone"
SECTION = "systemone_proxy"
UNLOCK = "experimental"

log = logging.getLogger(__name__)


def mount(mcp: FastMCP, config: AppConfig, transport: httpx2.AsyncBaseTransport | None = None) -> bool:
    """Add POST PATH to `mcp` if `config` has `[experimental.systemone_proxy]` and `unlock = ["experimental"]`; whether
    it did. Without the unlock, or with a section in error, it warns and leaves the route out: an experiment never
    stops Thalamus from starting. The section is read once, at start."""
    from thalamus.experimental.systemone_proxy.config import WHERE, proxy_settings
    from thalamus.experimental.systemone_proxy.route import SystemOneProxy

    experimental = config.experimental or {}
    others = sorted(set(experimental) - {SECTION})
    if others:
        log.warning("[experimental]: unknown sections ignored: %s", ", ".join(others))
    if SECTION not in experimental:
        return False
    if UNLOCK not in config.unlock:
        log.warning('%s ignored: it needs unlock = ["%s"] in %s', WHERE, UNLOCK, config.path)
        return False
    try:
        settings = proxy_settings(experimental[SECTION], config.path.parent)
    except ConfigError as exc:
        log.warning("%s ignored: %s", WHERE, exc)
        return False
    mcp.custom_route(PATH, methods=["POST"])(SystemOneProxy(settings, transport).handle)
    log.info("experimental System One proxy on %s -> %s", PATH, settings.endpoint)
    return True
