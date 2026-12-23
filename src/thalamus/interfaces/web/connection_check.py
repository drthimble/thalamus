""""Check" of a connection (page Sources, tab Connections), as Spine checks its connections: does its address answer,
and does it take the token? Only what the connection itself says is probed, no bank and no workspace (those are the
sources'; their own check goes further):

- `[wikis.*]`: `git ls-remote` of the clone address for the branch, with the token as the wiki source sends it; with a
  token also the forge's API (the token's rights on it, as information; an API the token may not read is no fault).
- `[hindsight.*]`: the MCP tool list of a bank a source names on it (own sources first, then the included sinks'
  banks), with the token as Bearer: Hindsight's MCP is per bank, its REST list of banks may be switched off. With no
  bank named on it nothing is probed (a warning).
- `[lightrag.*]`: POST `/documents/paginated` (the first page), with the token as X-API-Key.

A probe never sends a user's text, and its messages name no token. The result is smoke_lines, as a source's check."""

from __future__ import annotations

import tempfile
import time
from pathlib import Path
from typing import Any

import httpx2

from thalamus.core.config import ConfigError, optional_secret
from thalamus.core.connections import CONNECTION_KINDS, clone_url, forge_urls, hindsight_mcp_url
from thalamus.core.source import SmokeResult, describe, elapsed_ms, smoke_lines
from thalamus.core.stand import Stand
from thalamus.forges import FORGES
from thalamus.sources.hindsight.upstream import HindsightUpstream
from thalamus.sources.lightrag.upstream import LightRagUpstream
from thalamus.sources.wiki.repo import Git

TIMEOUT = 15.0  # seconds per probe request
TRANSPORT: httpx2.AsyncBaseTransport | None = None  # tests: an httpx2.MockTransport for the HTTP probes


def _banks(stand: Stand, name: str) -> list[str]:
    """The banks sources name on the Hindsight connection `name`: the own sources' in file order, then the banks of
    the included sinks; each once."""
    own = [raw.get("bank") for raw in stand.config.sources.values() if raw.get("hindsight") == name]
    included = [bank.bank for inc in stand.included.values() for bank in inc.banks if bank.hindsight == name]
    return list(dict.fromkeys(bank for bank in [*own, *included] if isinstance(bank, str) and bank))


def find_connection(stand: Stand, kind: str, name: str) -> tuple[dict[str, Any], Path] | None:
    """The block of the connection [kind.name] as the live state uses it (the own file's first, else the first
    included file's) and the directory its relative token_file counts from; None if there is none."""
    if kind not in CONNECTION_KINDS:
        return None
    own = stand.config.connections.get(kind, {}).get(name)
    if own is not None:
        return dict(own), stand.config.path.parent
    for path, inc in stand.included.items():
        block = inc.connections.get(kind, {}).get(name)
        if block is not None:
            return dict(block), path.parent  # its token_file is absolute already
    return None


async def _wiki(block: dict[str, Any], token: str | None, banks: list[str]) -> SmokeResult:
    started = time.perf_counter()
    branch = block.get("branch", "main")
    with tempfile.TemporaryDirectory(prefix="thalamus-check-") as home:
        out = await Git(Path(home), token).run("ls-remote", "--heads", clone_url(block["web_url"]), branch)
    if not out.strip():
        return SmokeResult("git", False, f"reachable, but there is no branch {branch!r}", elapsed_ms(started))
    detail = f"branch {branch} at {out.split()[0][:10].decode()}"
    forge = FORGES.get(block["forge"])
    if forge is not None and token is None:
        # Without a token the forge's API tells nothing of rights (GitHub and GitLab show none to an anonymous
        # caller); a public repository needs none for reading.
        detail += "; forge API not asked (no token)"
    elif forge is not None:
        api_url, _ = forge_urls(block["forge"], block["web_url"], branch)
        errors, notes = await forge(api_url, token, transport=TRANSPORT).check()
        if errors and errors[0].startswith("forge API not usable"):
            # git took the token: a token that may read the repository but not the API (GitLab's
            # read_repository) is enough for reading. Only writing needs more, which `thalamus smoke` checks.
            detail += ("; forge API not usable with this token (enough for reading; writing agent pages needs the "
                       "token's write rights there)")
        else:
            detail += "; forge API ok, " + ("read only" if errors else "push allowed")
            detail += ", admin" if notes else ""
    return SmokeResult("git", True, detail, elapsed_ms(started))


async def _hindsight(block: dict[str, Any], token: str | None, banks: list[str]) -> SmokeResult:
    started = time.perf_counter()
    if not banks:
        return SmokeResult("hindsight", True, "nothing probed", elapsed_ms(started),
                           ["no source names a bank on this connection: its MCP is per bank"])
    contract = await HindsightUpstream(hindsight_mcp_url(block["url"], banks[0]), token, TIMEOUT).contract()
    tools = len(contract["tools"])
    return SmokeResult("hindsight", True, f"MCP of bank {banks[0]}: {tools} tools", elapsed_ms(started))


async def _lightrag(block: dict[str, Any], token: str | None, banks: list[str]) -> SmokeResult:
    started = time.perf_counter()
    upstream = LightRagUpstream(block["url"], token, None, transport=TRANSPORT)
    await upstream.request("check", "POST", "/documents/paginated", TIMEOUT, {"page": 1, "page_size": 10})
    return SmokeResult("lightrag", True, "token accepted, documents listed", elapsed_ms(started))


PROBES = {"wikis": _wiki, "hindsight": _hindsight, "lightrag": _lightrag}


async def run_connection(stand: Stand, kind: str, name: str) -> list[str]:
    """The probe of the connection [kind.name] of `stand` as result lines (smoke_lines)."""
    title = f"[{kind}.{name}]"
    found = find_connection(stand, kind, name)
    if found is None:
        return smoke_lines(SmokeResult(title, False, "no such connection"))
    block, base = found
    try:
        token = optional_secret(block, "token", title, base)
    except ConfigError as exc:
        return smoke_lines(SmokeResult(title, False, str(exc)))
    started = time.perf_counter()
    try:
        result = await PROBES[kind](block, token, _banks(stand, name) if kind == "hindsight" else [])
    except Exception as exc:  # git, HTTP or a SourceError: its message names no token
        return smoke_lines(SmokeResult(title, False, describe(exc), elapsed_ms(started)))
    detail = f"{result.source}: {result.detail}"  # what was probed: git, hindsight, lightrag
    return smoke_lines(SmokeResult(title, result.ok, detail, result.latency_ms, result.warnings))
