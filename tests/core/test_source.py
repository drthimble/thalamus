import time

from fakes import FakeSource

from thalamus.core.guard import Guard, guarded
from thalamus.core.source import SourceStatus, describe, elapsed_ms, one_line, source_status


def test_elapsed_ms_counts_from_a_perf_counter_value():
    assert 1500 <= elapsed_ms(time.perf_counter() - 1.5) < 2500


def test_describe_names_the_type_and_the_message_if_there_is_one():
    assert describe(ValueError("bad url")) == "ValueError: bad url"
    assert describe(TimeoutError()) == "TimeoutError"


def test_one_line_flattens_and_caps_any_value():
    assert one_line("a\n  b\tc") == "a b c"
    assert one_line({"detail": "x"}) == "{'detail': 'x'}"
    capped = one_line("x" * 1000)
    assert len(capped) == 300 and capped.endswith("…")
    assert one_line("abcdef", limit=4) == "abc…"


class Plain(FakeSource):
    """A source without `status()`."""


class Reporting(FakeSource):
    def __init__(self, status=None, error=None):
        super().__init__()
        self._status, self._error = status, error

    async def status(self) -> SourceStatus:
        if self._error is not None:
            raise self._error
        return self._status


async def test_status_default_is_ready():
    assert await source_status(Plain()) == SourceStatus("ready")


async def test_status_asks_the_source():
    assert await source_status(Reporting(SourceStatus("warming"))) == SourceStatus("warming")
    wrapped = guarded(Reporting(SourceStatus("error", "check: 2 errors")), Guard("fake"))  # as a Stand holds it
    assert await source_status(wrapped) == SourceStatus("error", "check: 2 errors")


async def test_status_failure_names_only_the_type():
    assert await source_status(Reporting(error=ValueError("secret"))) == SourceStatus("error", "ValueError")
