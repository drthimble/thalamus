"""The `[server] log_queries` switch for every log of Thalamus. Without it no log holds anything about a user: no
user or token name, no arguments, no foreign text that may echo them. Live sets it on every switch of the Stand, so a
change takes effect at once; only the event loop writes it, hence a plain module value."""

from __future__ import annotations

HIDDEN = "(hidden: [server] log_queries is off)"

_on = False


def set_log_queries(on: bool) -> None:
    global _on
    _on = on


def log_queries() -> bool:
    return _on


def detail(text: object) -> str:
    """A foreign text (an upstream error, git output, an exception) for a log line: as it is with the switch on,
    else HIDDEN."""
    return str(text) if _on else HIDDEN


def exc_info(exc: BaseException) -> BaseException | None:
    """`exc_info` for a log call: the exception (traceback and text) with the switch on, else None; the line itself
    names the class."""
    return exc if _on else None
