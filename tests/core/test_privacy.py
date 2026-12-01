import ast
import asyncio
from pathlib import Path

from thalamus.core.privacy import HIDDEN, begin_check, detail, end_check, exc_info, log_queries, set_log_queries

SRC = Path(__file__).parents[2] / "src" / "thalamus"
LEVELS = {"debug", "info", "warning", "error", "exception", "critical"}

# Log calls the scan below reports although their text is Thalamus' own: (file below src/thalamus, piece of the call).
ALLOWED = [
    # A ConfigError names the problem of the admin's own file, never a value from it (test_stand: "bogus" stays out).
    ("core/stand.py", "config %s: %s; keeping the last good state"),
    ("experimental/systemone_proxy/__init__.py", "%s ignored: %s"),  # the same: a ConfigError of its section
    # A GitError's message is generic by design ("git fetch failed (exit 128)"); git's stderr goes through detail().
    ("sources/wiki/repo.py", "wiki sync failed: %s"),
    # The scope comes from the source's own capability table, not from outside.
    ("interfaces/mcp/server.py", "unexpected scope %r"),
]


def test_detail_hides_text_by_default():
    assert not log_queries()
    assert detail("q") == HIDDEN


def test_detail_passes_text_when_on():
    set_log_queries(True)
    assert log_queries()
    assert detail(ValueError("x")) == "x"


def test_exc_info_only_with_the_switch():
    exc = ValueError("q")
    assert exc_info(exc) is None
    set_log_queries(True)
    assert exc_info(exc) is exc


async def test_check_passes_text_without_the_switch():
    """The app's check sends only fixed probe texts: its foreign texts pass while it runs, in its own context only;
    the switch stays off."""
    exc = ValueError("q")

    async def in_the_check():
        begin_check()
        try:
            assert detail(exc) == "q" and exc_info(exc) is exc and not log_queries()
        finally:
            end_check()
        assert detail(exc) == HIDDEN and exc_info(exc) is None  # its mark counts no more

    await asyncio.create_task(in_the_check())
    assert detail(exc) == HIDDEN and exc_info(exc) is None


def _raw(arg: ast.expr) -> bool:
    """An argument that hands an exception's text to the log as it is: `exc`, `str(exc)`, `repr(exc)`,
    `task.exception()`."""
    if isinstance(arg, ast.Name):
        return arg.id == "exc"
    if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name) and arg.func.id in ("str", "repr"):
        return any(_raw(a) for a in arg.args)
    return isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute) and arg.func.attr == "exception"


def _suspect(call: ast.Call) -> bool:
    """A log call that may pass a foreign text unfiltered: `log.exception` (always a traceback), `%r`, `exc_info=`
    other than `exc_info(exc)`, or an exception as an argument."""
    fmt = call.args[0] if call.args else None
    filtered = all(
        isinstance(k.value, ast.Call) and isinstance(k.value.func, ast.Name) and k.value.func.id == "exc_info"
        for k in call.keywords
        if k.arg == "exc_info"
    )
    return (
        call.func.attr == "exception"
        or (isinstance(fmt, ast.Constant) and "%r" in str(fmt.value))
        or not filtered
        or any(_raw(arg) for arg in call.args[1:])
    )


def test_no_log_call_passes_foreign_text_raw():
    """Every log call of Thalamus hands foreign text (exceptions, upstream answers) through detail() or exc_info();
    the exceptions are ALLOWED, each with its reason."""
    found, used = [], set()
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(SRC).as_posix()
        for node in ast.walk(ast.parse(text)):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in LEVELS
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in ("log", "logger")
                and _suspect(node)
            ):
                continue
            segment = ast.get_source_segment(text, node) or ""
            allowed = [entry for entry in ALLOWED if entry[0] == rel and entry[1] in segment]
            if allowed:
                used.update(allowed)
            else:
                found.append(f"{rel}:{node.lineno}: {segment}")
    assert not found, "\n".join(found)
    assert used == set(ALLOWED)  # an entry that no longer matches goes
