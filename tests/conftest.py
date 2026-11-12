"""Fixtures for every test package."""

import pytest
from fake_tei import FakeTei


@pytest.fixture
def fake_tei() -> FakeTei:
    """The fake TEI embed server and reranker (tests/fake_tei.py)."""
    return FakeTei()
