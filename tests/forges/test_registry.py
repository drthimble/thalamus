from typing import get_args

import pytest

from thalamus.forges import FORGES, ForgeName, forge_urls


def test_forge_names_match_registry():
    assert set(get_args(ForgeName)) == set(FORGES)


@pytest.mark.parametrize("cls", FORGES.values())
def test_every_forge_has_its_parts(cls):
    assert isinstance(cls.NAME, str) and cls.NAME
    for part in ("api_of", "page_prefix", "slug", "open_pr", "check"):
        assert callable(getattr(cls, part))


def test_forge_urls_of_an_unknown_forge():
    with pytest.raises(ValueError, match="unknown forge"):
        forge_urls("bitbucket", "https://h/o/r", "main")


def test_forge_urls_quote_the_branch():
    assert forge_urls("forgejo", "https://h/o/r", "a b/c") == (
        "https://h/api/v1/repos/o/r",
        "https://h/o/r/src/branch/a%20b/c/",
    )
    assert forge_urls("gitlab", "https://h/g/s/p", "main") == (
        "https://h/api/v4/projects/g%2Fs%2Fp",
        "https://h/g/s/p/-/blob/main/",
    )
    assert forge_urls("github", "https://github.com/o/r", "a b/c") == (
        "https://api.github.com/repos/o/r",
        "https://github.com/o/r/blob/a%20b/c/",
    )
