"""Fixtures for every test package."""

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
