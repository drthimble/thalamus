import pytest
from pydantic import ValidationError

from knowledge_proxy.core.semantic import SemanticConfig


def test_semantic_defaults():
    cfg = SemanticConfig(embed_url="http://tei:30008", rerank_url="http://tei:30009")
    assert (cfg.batch_size, cfg.max_concurrent, cfg.rerank_candidates, cfg.rerank_max_chars) == (32, 2, 20, 1000)
    assert (cfg.query_timeout, cfg.index_timeout) == (10.0, 120.0)
    assert cfg.rerank_token_env is None and cfg.rerank_token_file is None and cfg.rerank_model is None


@pytest.mark.parametrize(
    "override",
    [
        {"batch_size": 0},
        {"max_concurrent": 0},
        {"query_timeout": "0s"},
        {"rerank_candidates": 1},
        {"rerank_max_chars": 10},
        {"rerank_token_env": ""},
        {"rerank_token_file": ""},
        {"rerank_model": ""},
        {"embed_url": "tei:1"},
        {"embed_url": "http://"},
    ],
)
def test_semantic_rejects(override):
    with pytest.raises(ValidationError):
        SemanticConfig(**{"embed_url": "http://e", "rerank_url": "http://r", **override})
