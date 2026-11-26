"""When an upstream at a local address cannot be connected to on macOS, its Local Network permission is the likely
cause: macOS asks once per program whether it may reach the local network, and uv's Python has no app bundle, so the
permission belongs to the interpreter's file (System Settings shows it by that name, e.g. "python3.14") and is asked
again after every Python upgrade. Thalamus cannot read the permission; it only says where to look."""

from __future__ import annotations

import ipaddress
import sys
from pathlib import Path
from urllib.parse import urlsplit


def local_address(url: str) -> bool:
    """The host of `url` is a private or link-local IP address (not loopback) or a `.local` name."""
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return False
    if not host:
        return False
    if host.endswith(".local"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return (address.is_private or address.is_link_local) and not address.is_loopback


def connect_error(exc: BaseException) -> bool:
    """`exc`, its causes, contexts or group members hold an OSError other than a timeout: the connection itself
    failed (refused, no route), not the answer."""
    seen: set[int] = set()
    todo: list[BaseException | None] = [exc]
    while todo:
        error = todo.pop()
        if error is None or id(error) in seen:
            continue
        seen.add(id(error))
        if isinstance(error, OSError) and not isinstance(error, TimeoutError):
            return True
        todo += [error.__cause__, error.__context__, *getattr(error, "exceptions", ())]
    return False


def applies(url: str, exc: BaseException) -> bool:
    """On macOS, a failed connection to a local address."""
    return sys.platform == "darwin" and local_address(url) and connect_error(exc)


def interpreter() -> str:
    """The name macOS lists the permission under: the running Python's file, e.g. python3.14."""
    return Path(sys.executable).resolve().name
