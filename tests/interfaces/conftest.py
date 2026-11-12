"""Interface fixtures."""

import pytest


@pytest.fixture
def log_path(tmp_path):
    """Where the server under test writes its call log."""
    return tmp_path / "calls.jsonl"
