import pytest
from pydantic import ValidationError

from thalamus.core.connections import (
    CONNECTION_KINDS,
    SOURCE_KEY,
    HindsightConnection,
    LightRagConnection,
    WikiConnection,
    forge_urls,
    hindsight_mcp_url,
)


def test_forgejo_urls():
    assert forge_urls("forgejo", "https://git.example.com/team/homelab", "main") == (
        "https://git.example.com/api/v1/repos/team/homelab",
        "https://git.example.com/team/homelab/src/branch/main/",
    )


def test_gitlab_urls_with_subgroups():
    assert forge_urls("gitlab", "https://gitlab.com/team/docs/wiki", "dev") == (
        "https://gitlab.com/api/v4/projects/team%2Fdocs%2Fwiki",
        "https://gitlab.com/team/docs/wiki/-/blob/dev/",
    )


def test_branch_is_quoted_in_page_prefix():
    _, prefix = forge_urls("forgejo", "http://git.x:3000/a/b", "feature/ä b")
    assert prefix == "http://git.x:3000/a/b/src/branch/feature/%C3%A4%20b/"


@pytest.mark.parametrize(
    "bad", ["https://git.x/a/b/", "https://git.x/a/b.git", "https://git.x/a", "https://u:p@git.x/a/b"]
)
def test_forgejo_rejects_non_repo_pages(bad):
    with pytest.raises(ValueError) as exc:
        forge_urls("forgejo", bad, "main")
    assert "p@" not in str(exc.value)


@pytest.mark.parametrize(
    "bad",
    ["https://git.x/a/b/c", "https://git.x/./b", "https://git.x/a/..", "ssh://git.x/a/b", "https://git.x/a/b?x=1"],
)
def test_forgejo_rejects_sub_paths_dots_and_other_schemes(bad):
    with pytest.raises(ValueError):
        forge_urls("forgejo", bad, "main")


@pytest.mark.parametrize(
    "bad", ["https://gitlab.com/a", "https://gitlab.com/a/b/", "https://gitlab.com/a/b.git", "https://gitlab.com/a/-/b",
            "https://gitlab.com/a/../b", "https://tok@gitlab.com/a/b"]
)
def test_gitlab_rejects_non_project_pages(bad):
    with pytest.raises(ValueError) as exc:
        forge_urls("gitlab", bad, "main")
    assert "tok" not in str(exc.value)


def test_unknown_forge():
    with pytest.raises(ValueError, match="forgejo"):
        forge_urls("gitea", "https://git.x/a/b", "main")


def test_wiki_connection_defaults():
    conn = WikiConnection(web_url="https://git.x/a/b", repo_url="https://git.x/a/b.git", forge="forgejo")
    assert (conn.branch, conn.token_env, conn.token_file, conn.description) == ("main", None, None, None)


def test_wiki_connection_rejects_ssh_repo_url():
    with pytest.raises(ValidationError, match="Thalamus clones over http"):
        WikiConnection(web_url="https://git.x/a/b", repo_url="git@git.x:a/b.git", forge="forgejo")


def test_wiki_connection_accepts_file_repo_url():
    assert WikiConnection(web_url="https://git.x/a/b", repo_url="file:///tmp/repo", forge="forgejo").repo_url


@pytest.mark.parametrize("field", ["repo_url", "web_url"])
def test_wiki_connection_rejects_credentials_without_echo(field):
    urls = {"web_url": "https://git.x/a/b", "repo_url": "https://git.x/a/b.git"}
    urls[field] = urls[field].replace("https://", "https://user:s3cret@")
    with pytest.raises(ValidationError) as exc:
        WikiConnection(forge="forgejo", **urls)
    assert "s3cret" not in str(exc.value)


def test_wiki_connection_web_url_must_fit_forge():
    with pytest.raises(ValidationError, match="web_url"):
        WikiConnection(web_url="https://gitlab.com/a/b/c", repo_url="https://gitlab.com/a/b/c.git", forge="forgejo")
    assert WikiConnection(web_url="https://gitlab.com/a/b/c", repo_url="https://gitlab.com/a/b/c.git", forge="gitlab")


def test_wiki_connection_rejects_bad_branch_and_unknown_keys():
    with pytest.raises(ValidationError):
        WikiConnection(web_url="https://git.x/a/b", repo_url="https://git.x/a/b.git", forge="forgejo", branch="-x")
    with pytest.raises(ValidationError):
        WikiConnection(web_url="https://git.x/a/b", repo_url="https://git.x/a/b.git", forge="forgejo", type="wiki")


@pytest.mark.parametrize("model", [HindsightConnection, LightRagConnection])
def test_service_connection_url_rules(model):
    assert model(url="http://h:8888", token_env="TOKEN").token_env == "TOKEN"
    with pytest.raises(ValidationError):
        model(url="h:8888")
    with pytest.raises(ValidationError) as exc:
        model(url="http://key@h:8888")
    assert "key@" not in str(exc.value)


def test_hindsight_mcp_url():
    assert hindsight_mcp_url("http://h:8888/", "knowledge") == "http://h:8888/mcp/knowledge/"


def test_hindsight_mcp_url_quotes_bank():
    assert hindsight_mcp_url("http://h:8888", "a/b c") == "http://h:8888/mcp/a%2Fb%20c/"


def test_connection_kinds_and_source_keys():
    assert CONNECTION_KINDS == {
        "wikis": WikiConnection,
        "hindsight": HindsightConnection,
        "lightrag": LightRagConnection,
    }
    assert SOURCE_KEY == {"wikis": "wiki", "hindsight": "hindsight", "lightrag": "lightrag"}
