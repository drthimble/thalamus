"""LightRAG fixtures: the fake upstream from tests/fake_lightrag.py."""

import pytest

from fake_lightrag import FakeLightRag


@pytest.fixture
def fake_lightrag() -> FakeLightRag:
    return FakeLightRag()
