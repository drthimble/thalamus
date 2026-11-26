"""The `[server] log_queries` switch for every log of Thalamus. Without it no log holds anything about a user: no
user or token name, no arguments, no foreign text that may echo them. Live sets it on every switch of the Stand, so a
change takes effect at once; only the event loop writes it, hence a plain module value.

The app's check (interfaces.web.check) sends only fixed probe texts, nothing of a user: in its context (in_check)
foreign texts pass as with the switch on. The check's task marks its context (begin_check), the tasks it starts
inherit the mark; the mark counts only while that check runs (`_active`), so a task the check started that lives on
(a wiki's index fill) is no part of it once it ended, nor of the next check."""

from __future__ import annotations

from contextvars import ContextVar

HIDDEN = "(hidden: [server] log_queries is off)"

_on = False
checking: ContextVar[object | None] = ContextVar("checking", default=None)  # the mark of the check of a context
_active: object | None = None  # the mark of the check that runs now


def set_log_queries(on: bool) -> None:
    global _on
    _on = on


def log_queries() -> bool:
    return _on


def begin_check() -> None:
    """Mark the current context (the check's task) as the check that runs now."""
    global _active
    _active = object()
    checking.set(_active)


def end_check() -> None:
    """The check ended: no context is part of it any more."""
    global _active
    _active = None


def in_check() -> bool:
    """Whether the current context belongs to the check that runs now."""
    mark = checking.get()
    return mark is not None and mark is _active


def detail(text: object) -> str:
    """A foreign text (an upstream error, git output, an exception) for a log line: as it is with the switch on or in
    a check, else HIDDEN."""
    return str(text) if _on or in_check() else HIDDEN


def exc_info(exc: BaseException) -> BaseException | None:
    """`exc_info` for a log call: the exception (traceback and text) with the switch on or in a check, else None;
    the line itself names the class."""
    return exc if _on or in_check() else None
