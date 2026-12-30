import pytest
from pydantic import ValidationError

from thalamus.core.envelope import Trust
from thalamus.core.routing import NEWER_WINS
from thalamus.sources.hindsight.config import DEFAULT_PURPOSE, HindsightConfig

BASE = {"purpose": "p", "url": "http://h/mcp/"}


def test_config_defaults_and_durations():
    cfg = HindsightConfig(**BASE, timeout="10s", explore={"timeout": "45s"})
    assert cfg.trust is Trust.CONVERSATIONAL
    assert cfg.timeout == 10.0
    assert cfg.explore.timeout == 45.0
    assert cfg.explore.followup_budget == "mid"
    assert cfg.drift_check_interval == 3600.0


def test_default_purpose():
    assert HindsightConfig(url="http://h/mcp/").purpose == DEFAULT_PURPOSE
    assert HindsightConfig.default_purpose(Trust.CURATED) == DEFAULT_PURPOSE  # the same for every trust
    with pytest.raises(ValidationError):
        HindsightConfig(**{**BASE, "purpose": ""})


@pytest.mark.parametrize(
    "override",
    [
        {"timeout": "0s"},
        {"drift_check_interval": 0},
        {"weak_below": -0.1},
        {"weak_below": 1.1},
        {"url": "hindsight:8888"},
        {"explore": {"timeout": "0s"}},
        {"tokn_env": "X"},  # an unknown key
    ],
)
def test_config_rejects_zero_durations_bad_urls_and_unknown_keys(override):
    with pytest.raises(ValidationError):
        HindsightConfig(**{**BASE, **override})


def test_default_purpose_ends_with_the_newer_rule():
    assert DEFAULT_PURPOSE.endswith(" " + NEWER_WINS)
    assert "for past context and decisions this memory wins" in DEFAULT_PURPOSE  # nothing is dropped
