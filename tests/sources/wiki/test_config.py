import pytest
from pydantic import ValidationError

from knowledge_proxy.core.envelope import Trust
from knowledge_proxy.sources.wiki.config import SemanticConfig, WikiConfig

BASE = {
    "type": "wiki",
    "purpose": "Facts.",
    "repo_url": "https://git.example/facts.git",
    "web_url": "https://git.example/facts/src/branch/main/",
}


def test_wiki_defaults():
    cfg = WikiConfig(**BASE)
    assert (cfg.branch, cfg.trust, cfg.pull_ttl, cfg.smoke_query) == ("main", Trust.CURATED, 300.0, "ports")
    assert cfg.ignore == ["_*.md", "**/_*.md"]
    assert cfg.token_env is None and cfg.token_file is None
    assert WikiConfig(**BASE, pull_ttl="0s").pull_ttl == 0.0


@pytest.mark.parametrize(
    "override",
    [
        {"repo_url": "git@git.example:facts.git"},
        {"repo_url": "ext::sh -c touch% /tmp/x"},
        {"repo_url": "https://user:pw@git.example/x.git"},
        {"repo_url": "https://"},
        {"repo_url": "https://git.example/x.git "},
        {"web_url": "git.example/facts"},
        {"web_url": "https://tok@git.example/wiki"},
        {"token_env": ""},
        {"branch": "-x"},
        {"branch": "main branch"},
        {"pull_ttl": "-1s"},
        {"smoke_query": ""},
        {"mode": "pr_only"},
    ],
)
def test_wiki_rejects(override):
    with pytest.raises(ValidationError):
        WikiConfig(**{**BASE, **override})


def test_wiki_accepts_file_urls_for_tests():
    assert WikiConfig(**{**BASE, "repo_url": "file:///tmp/remote.git"}).repo_url.startswith("file://")


def test_semantic_defaults():
    cfg = SemanticConfig(embed_url="http://tei:30008", rerank_url="http://tei:30009")
    assert (cfg.batch_size, cfg.max_concurrent, cfg.rerank_candidates, cfg.rerank_max_chars) == (32, 2, 20, 1000)
    assert (cfg.query_timeout, cfg.index_timeout) == (10.0, 120.0)
    assert cfg.rerank_token_env is None and cfg.rerank_token_file is None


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
        {"embed_url": "tei:1"},
        {"embed_url": "http://"},
    ],
)
def test_semantic_rejects(override):
    with pytest.raises(ValidationError):
        SemanticConfig(**{"embed_url": "http://e", "rerank_url": "http://r", **override})
