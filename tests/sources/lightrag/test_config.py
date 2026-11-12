import pytest
from pydantic import ValidationError

from knowledge_proxy.core.envelope import Trust
from knowledge_proxy.sources.lightrag.config import LightRagConfig


def config(**overrides):
    return LightRagConfig(**{"type": "lightrag", "purpose": "p", "url": "http://rag:9621", **overrides})


def test_config_defaults():
    cfg = config(timeout="10s")
    assert cfg.trust is Trust.SELECTED
    assert (cfg.timeout, cfg.ask_timeout, cfg.drift_check_interval) == (10.0, 120.0, 3600.0)
    assert (cfg.max_tokens, cfg.smoke_query, cfg.workspace) == (8000, "overview", None)


@pytest.mark.parametrize(
    "overrides",
    [
        {"url": "rag:9621"},
        {"url": "http://user:pw@rag:9621"},
        {"url": "http:///key@rag:9621"},
        {"workspace": "two words"},
        {"max_tokens": 0},
        {"max_tokens": 30001},
        {"smoke_query": "ab"},
        {"tokn_file": "/run/secrets/x"},
    ],
    ids=[
        "url", "url-credentials", "url-no-host", "workspace", "max-tokens-0", "max-tokens-high", "smoke-query",
        "unknown-key",
    ],
)
def test_config_rejects(overrides):
    with pytest.raises(ValidationError):
        config(**overrides)
