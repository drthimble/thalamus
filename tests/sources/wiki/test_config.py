import pytest
from pydantic import ValidationError

from thalamus.core.envelope import Trust
from thalamus.sources.wiki.config import CURATED_PURPOSE, NOTES_PURPOSE, WikiConfig

FORGE = {"type": "forgejo", "api_url": "https://git.example/api/v1/repos/tc/facts"}
GITLAB = {"type": "gitlab", "api_url": "https://git.example/api/v4/projects/tc%2Ffacts"}
BASE = {
    "purpose": "Facts.",
    "repo_url": "https://git.example/facts.git",
    "page_url": "https://git.example/facts/src/branch/main/",
    "forge": FORGE,
}
PR = {"mode": "pr_only", "token_env": "KP_WIKI_TOKEN"}


def test_wiki_defaults():
    cfg = WikiConfig(**BASE)
    assert (cfg.branch, cfg.trust, cfg.pull_ttl, cfg.smoke_query) == ("main", Trust.CURATED, 300.0, "ports")
    assert cfg.ignore == ["**/_*", "**/_*/**"]
    assert cfg.token_env is None and cfg.token_file is None
    assert WikiConfig(**BASE, pull_ttl="0s").pull_ttl == 0.0
    assert (cfg.mode, cfg.max_changes, cfg.max_page_kb) == ("read", 20, 100)
    assert (cfg.forge.type, cfg.forge.api_url) == ("forgejo", FORGE["api_url"])  # always set: from the connection


def test_branch_follows_the_connection_rule():
    """The branch comes from the connection: the source takes every branch the connection takes (git's rules)."""
    assert WikiConfig(**BASE, branch="release+1").branch == "release+1"
    with pytest.raises(ValidationError, match="not a branch name"):
        WikiConfig(**BASE, branch="a..b")


def test_default_purpose_follows_trust():
    bare = {key: value for key, value in BASE.items() if key != "purpose"}
    assert WikiConfig(**bare).purpose == CURATED_PURPOSE == WikiConfig.default_purpose(Trust.CURATED)
    for trust in ("selected", "conversational", "unverified", "external"):
        assert WikiConfig(**bare, trust=trust).purpose == NOTES_PURPOSE == WikiConfig.default_purpose(Trust(trust))
    assert WikiConfig(**BASE, trust="unverified").purpose == "Facts."  # an own purpose wins
    with pytest.raises(ValidationError):
        WikiConfig(**{**BASE, "purpose": ""})


def test_write_modes():
    pr = WikiConfig(**BASE, **PR)
    assert (pr.mode, pr.forge.type, pr.forge.api_url) == ("pr_only", "forgejo", FORGE["api_url"])
    direct = WikiConfig(**BASE, mode="direct_write", trust="unverified", token_file="/run/secrets/agent_wiki_token")
    assert direct.mode == "direct_write"
    assert WikiConfig(**BASE, **{**PR, "mode": "direct_write"}, trust="external").forge.type == "forgejo"


def test_a_forge_without_pull_requests_serves_read_and_direct_write():
    assert WikiConfig(**{**BASE, "forge": GITLAB}).forge.type == "gitlab"
    direct = WikiConfig(**{**BASE, "forge": GITLAB}, mode="direct_write", trust="unverified", token_env="T")
    assert (direct.mode, direct.forge.type) == ("direct_write", "gitlab")


def test_pr_only_needs_a_forge_that_opens_pull_requests():
    with pytest.raises(ValidationError, match=r"pr_only needs a forge that opens pull requests \(forgejo\)"):
        WikiConfig(**{**BASE, **PR, "forge": GITLAB})


def test_forge_is_required():
    with pytest.raises(ValidationError, match="forge"):
        WikiConfig(**{key: value for key, value in BASE.items() if key != "forge"})


@pytest.mark.parametrize(
    "override",
    [
        {"repo_url": "git@git.example:facts.git"},
        {"repo_url": "ext::sh -c touch% /tmp/x"},
        {"repo_url": "https://user:pw@git.example/x.git"},
        {"repo_url": "https://"},
        {"repo_url": "https:///bot@git.example/tc/facts.git"},  # empty host: git reads "bot@git.example" as userinfo
        {"repo_url": "https://git.example/x.git "},
        {"page_url": "git.example/facts"},
        {"page_url": "https://tok@git.example/wiki"},
        {"token_env": ""},
        {"branch": "-x"},
        {"branch": "main branch"},
        {"pull_ttl": "-1s"},
        {"smoke_query": ""},
        {"mode": "pr_only"},
        {"mode": "write"},
        {**PR, "forge": None},  # pr_only needs a forge
        {"forge": None},  # always set: from the connection
        {**PR, "token_env": None},  # a write mode needs a token
        {**PR, "forge": {**FORGE, "type": "github"}},
        {"forge": {**FORGE, "type": "github"}},
        {**PR, "forge": GITLAB},  # GitLab opens no pull requests (yet)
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
