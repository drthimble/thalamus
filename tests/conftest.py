"""Fixtures for every test package."""

import logging

import pytest
from fake_tei import FakeTei

from thalamus.core.privacy import set_log_queries


@pytest.fixture
def fake_tei() -> FakeTei:
    """The fake TEI embed server and reranker (tests/fake_tei.py)."""
    return FakeTei()


@pytest.fixture(autouse=True)
def privacy_off():
    """Every test starts with `log_queries` off, the default, and leaves it off: the switch is process-wide."""
    set_log_queries(False)
    yield
    set_log_queries(False)


@pytest.fixture
def own_log(caplog):
    """`own_log()`: the INFO and higher records of Thalamus' own loggers, as caplog.text formats them (tracebacks
    included); without the records of libraries and of in-process fakes, which log what they like."""
    caplog.set_level(logging.INFO)

    def text() -> str:
        return "\n".join(caplog.handler.format(r) for r in caplog.records if r.name.startswith("thalamus."))

    return text
