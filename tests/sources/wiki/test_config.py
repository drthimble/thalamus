import pytest
from pydantic import ValidationError

from knowledge_proxy.core.envelope import Trust
from knowledge_proxy.sources.wiki.config import WikiConfig

BASE = {
    "type": "wiki",
    "purpose": "Facts.",
    "repo_url": "https://git.example/facts.git",
    "web_url": "https://git.example/facts/src/branch/main/",
}
FORGE = {"type": "forgejo", "api_url": "https://git.example/api/v1/repos/tc/facts"}
PR = {"mode": "pr_only", "token_env": "KP_WIKI_TOKEN", "forge": FORGE}


def test_wiki_defaults():
    cfg = WikiConfig(**BASE)
    assert (cfg.branch, cfg.trust, cfg.pull_ttl, cfg.smoke_query) == ("main", Trust.CURATED, 300.0, "ports")
    assert cfg.ignore == ["_*.md", "**/_*.md"]
    assert cfg.token_env is None and cfg.token_file is None
    assert WikiConfig(**BASE, pull_ttl="0s").pull_ttl == 0.0
    assert (cfg.mode, cfg.forge, cfg.max_changes, cfg.max_page_kb) == ("read", None, 20, 100)


def test_write_modes():
    pr = WikiConfig(**BASE, **PR)
    assert (pr.mode, pr.forge.type, pr.forge.api_url) == ("pr_only", "forgejo", FORGE["api_url"])
    direct = WikiConfig(**BASE, mode="direct_write", trust="unverified", token_file="/run/secrets/agent_wiki_token")
    assert (direct.mode, direct.forge) == ("direct_write", None)  # forge is optional for direct_write
    assert WikiConfig(**BASE, **{**PR, "mode": "direct_write"}, trust="external").forge.type == "forgejo"


@pytest.mark.parametrize(
    "override",
    [
        {"repo_url": "git@git.example:facts.git"},
        {"repo_url": "ext::sh -c touch% /tmp/x"},
        {"repo_url": "https://user:pw@git.example/x.git"},
        {"repo_url": "https://"},
        {"repo_url": "https:///bot@git.example/tc/facts.git"},  # empty host: git reads "bot@git.example" as userinfo
        {"repo_url": "https://git.example/x.git "},
        {"web_url": "git.example/facts"},
        {"web_url": "https://tok@git.example/wiki"},
        {"token_env": ""},
        {"branch": "-x"},
        {"branch": "main branch"},
        {"pull_ttl": "-1s"},
        {"smoke_query": ""},
        {"mode": "pr_only"},
        {"mode": "write"},
        {**PR, "forge": None},  # pr_only needs a forge
        {**PR, "token_env": None},  # a write mode needs a token
        {**PR, "mode": "read"},  # a forge without a write mode
        {**PR, "forge": {**FORGE, "type": "github"}},
        {**PR, "forge": {**FORGE, "api_url": "https://bot:pw@git.example/api/v1/repos/tc/facts"}},
        {**PR, "forge": {**FORGE, "api_url": FORGE["api_url"] + "?access_token=x"}},  # api_url is logged
        {**PR, "forge": {"type": "forgejo"}},
        {**PR, "forge": {**FORGE, "token": "x"}},
        {"mode": "direct_write", "token_env": "KP_WIKI_TOKEN"},  # trust curated by default
        {"mode": "direct_write", "token_env": "KP_WIKI_TOKEN", "trust": "conversational"},
        {"max_changes": 0},
        {"max_page_kb": 2000},
    ],
)
def test_wiki_rejects(override):
    with pytest.raises(ValidationError):
        WikiConfig(**{**BASE, **override})


def test_wiki_accepts_file_urls_for_tests():
    assert WikiConfig(**{**BASE, "repo_url": "file:///tmp/remote.git"}).repo_url.startswith("file://")
