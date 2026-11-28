"""The snippets that connect a client to Thalamus with a new token (spec §5.12), shown once beside it on the page
Access: Claude Code's command (PowerShell on Windows), Claude Desktop's block for claude_desktop_config.json (through
mcp-remote, which speaks stdio to Claude Desktop and HTTP to Thalamus), Hermes Agent's block for its config.yaml with
the line for its .env that holds the token (plan 20, §5.3), and the address and header for any other client. The
commands fit the system Thalamus runs on (`platform`). A snippet's label and notes are keys of the catalogs; the
template makes their texts."""

from __future__ import annotations

import json
import re
import shlex
import sys
from dataclasses import dataclass

KINDS = ("claude_code", "claude_desktop", "hermes", "other")  # userdb.Kind, in the page's order
# The default `wait` of a kind's token (seconds; None = wait until the end): Claude Desktop gives up on a call after
# 60 s, so a slower one returns a job ticket after 40 s.
# Hermes waits HERMES_TIMEOUT per call (its snippet sets it), so it waits until the end like Claude Code.
DEFAULT_WAIT: dict[str, float | None] = {"claude_code": None, "claude_desktop": 40.0, "hermes": None, "other": None}
HERMES_TIMEOUT, HERMES_CONNECT_TIMEOUT = 300, 30  # seconds, as in the user's running Hermes
CLAUDE_CODE_TIMEOUT_MS = 600_000  # Claude Code's limit per call with add-json: 10 minutes
_PLAIN = re.compile(r"[A-Za-z0-9_.-]+")  # a server name PowerShell takes without quotes
# A server name YAML takes as a string key without quotes: starts with a letter (no number) and is no word that YAML
# 1.1 reads as a boolean or null.
_YAML_PLAIN = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_YAML_WORDS = frozenset({"y", "n", "yes", "no", "true", "false", "on", "off", "null"})


@dataclass(frozen=True)
class Snippet:
    label: str  # catalog key
    text: str
    notes: tuple[str, ...] = ()  # catalog keys


def _powershell(word: str) -> str:
    return word if _PLAIN.fullmatch(word) else "'" + word.replace("'", "''") + "'"


def _desktop_path_note(platform: str) -> str:
    if platform == "darwin":
        return "tokens.notes.desktop_path_macos"
    if platform == "win32":
        return "tokens.notes.desktop_path_windows"
    return "tokens.notes.desktop_path_other"


def hermes_env_name(server: str) -> str:
    """The variable in Hermes' .env that holds the token of the server `server` ([server] name): MCP_<NAME>_API_KEY,
    after the user's own MCP_KNOWLEDGE_PROXY_API_KEY."""
    return "MCP_" + re.sub(r"[^A-Za-z0-9]", "_", server).upper() + "_API_KEY"


def _hermes(name: str, url: str, token: str) -> list[Snippet]:
    env = hermes_env_name(name)
    plain = _YAML_PLAIN.fullmatch(name) and name.casefold() not in _YAML_WORDS
    key = name if plain else json.dumps(name, ensure_ascii=False)
    block = "\n".join((
        "mcp_servers:",
        f"  {key}:",
        f"    url: {url}",
        "    headers:",
        f"      Authorization: Bearer ${{{env}}}",
        f"    timeout: {HERMES_TIMEOUT}",
        f"    connect_timeout: {HERMES_CONNECT_TIMEOUT}",
        "    enabled: true",
    ))
    notes = ("tokens.notes.hermes_config", "tokens.notes.hermes_reload", "tokens.notes.hermes_container")
    return [Snippet("tokens.snippet.hermes_config", block, notes),
            Snippet("tokens.snippet.hermes_env", f"{env}={token}", ("tokens.notes.hermes_env",))]


def snippets(
    kind: str,
    *,
    name: str,
    port: int,
    token: str,
    platform: str = sys.platform,
    everywhere: bool = False,
    host: str | None = None,
) -> list[Snippet]:
    """The snippets that connect a client of `kind` to the server `name` ([server] name) at `host` ([server]
    public_host; None: 127.0.0.1) on `port` with `token`. `everywhere`: the app listens on every address ([server] host
    = "0.0.0.0"); without a `host` the first snippet then gets a note that a client on another computer or in a
    container uses this computer's address instead of 127.0.0.1 (public_host puts it in)."""
    shown = _snippets(kind, name=name, url=f"http://{host or '127.0.0.1'}:{port}/mcp", token=token, platform=platform)
    if everywhere and not host:
        first = shown[0]
        shown[0] = Snippet(first.label, first.text, (*first.notes, "tokens.notes.other_computer"))
    return shown


def _snippets(kind: str, *, name: str, url: str, token: str, platform: str) -> list[Snippet]:
    bearer = f"Bearer {token}"
    if kind == "claude_code" and platform == "win32":
        command = f'claude mcp add --transport http {_powershell(name)} {url} --header "Authorization: {bearer}"'
        return [Snippet("tokens.snippet.powershell", command, ("tokens.notes.default_timeout",))]
    if kind == "claude_code":
        config = {"type": "http", "url": url, "headers": {"Authorization": bearer}, "timeout": CLAUDE_CODE_TIMEOUT_MS}
        payload = json.dumps(config, separators=(",", ":"))  # no "'" in it: the url and token have none
        command = f"claude mcp add-json {shlex.quote(name)} '{payload}'"
        return [Snippet("tokens.snippet.command", command, ("tokens.notes.terminal",))]
    if kind == "claude_desktop":
        server = {
            "command": "npx",
            # -y: npx installs mcp-remote without asking; Claude Desktop has no terminal to answer, it would hang.
            "args": ["-y", "mcp-remote", url, "--allow-http", "--header", "Authorization:${THALAMUS_AUTH}"],
            "env": {"THALAMUS_AUTH": bearer},
        }
        block = json.dumps({"mcpServers": {name: server}}, indent=2, ensure_ascii=False)
        notes = (_desktop_path_note(platform), "tokens.notes.desktop_quit", "tokens.notes.desktop_node")
        return [Snippet("tokens.snippet.desktop", block, notes)]
    if kind == "hermes":
        return _hermes(name, url, token)
    if kind == "other":
        return [Snippet("tokens.snippet.other", f"URL: {url}\nAuthorization: {bearer}", ("tokens.notes.other",))]
    raise ValueError(f"unknown kind of client {kind!r}")
