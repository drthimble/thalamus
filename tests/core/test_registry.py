import logging
from dataclasses import replace
from pathlib import Path

import pytest

from fakes import FakeSource, app
from thalamus.core.capability import Capability
from thalamus.core.config import ConfigError
from thalamus.core.registry import _builders, accept_tools, build_source, build_sources, source_models
from thalamus.core.resolve import SourceSpec
from thalamus.forges.gitlab import GitLabForge

GITLAB = {
    "purpose": "p",
    "repo_url": "file:///r",
    "branch": "main",
    "page_url": "https://g.x/a/b/src/branch/main/",
    "forge": {"type": "gitlab", "api_url": "https://g.x/api/v4/projects/a%2Fb"},
}
spec_gitlab = SourceSpec("w", "wiki", GITLAB, None, "f")


class Echo(FakeSource):
    """A source whose one tool is `tool` instead of `<name>_echo`."""

    def __init__(self, name: str, tool: str):
        super().__init__(name)
        self.tool = tool

    def capabilities(self):
        handler = super().capabilities()[0].handler
        return [Capability(self.tool, "Echo.", f"{self.name}:read", handler, timeout=10.0)]


def test_build_source_from_spec(tmp_path):
    section = {
        "purpose": "p",
        "repo_url": "file:///r",
        "branch": "main",
        "page_url": "https://g.x/a/b/src/branch/main/",
        "forge": {"type": "gitlab", "api_url": "https://g.x/api/v4/projects/a%2Fb"},
    }
    source = build_source(SourceSpec("w", "wiki", section, None, "f"), app(tmp_path))
    assert source.name == "w" and source.forge is None and source.writer is None  # no token: reads only


def test_a_token_on_gitlab_builds_its_forge(tmp_path, monkeypatch):
    monkeypatch.setenv("T", "tok")
    spec = replace(spec_gitlab, section={**spec_gitlab.section, "token_env": "T"})
    source = build_source(spec, app(tmp_path))
    assert isinstance(source.forge, GitLabForge) and source.writer is not None


def test_an_unknown_key_of_a_wiki_is_an_error(tmp_path):
    spec = replace(spec_gitlab, section={**spec_gitlab.section, "mode": "pr_only"})
    with pytest.raises(ConfigError, match=r"unknown key\(s\): mode; valid: "):
        build_source(spec, app(tmp_path))


def test_build_source_passes_the_section_and_app_to_the_kinds_builder(tmp_path):
    seen = []

    def builder(name, section, a):
        seen.append((name, section, a))
        return FakeSource(name)

    cfg = app(tmp_path)
    source = build_source(SourceSpec("alpha", "hindsight", {"x": 1}, None, "f"), cfg, builders={"hindsight": builder})
    assert source.name == "alpha" and seen == [("alpha", {"x": 1}, cfg)]


def test_build_source_rejects_a_mismatched_source(tmp_path):
    spec = SourceSpec("alpha", "lightrag", {}, None, "f")
    with pytest.raises(ConfigError, match="mismatched source"):
        build_source(spec, app(tmp_path), builders={"lightrag": lambda name, section, a: FakeSource("other")})
    with pytest.raises(ConfigError, match="mismatched source"):
        build_source(spec, app(tmp_path), builders={"lightrag": lambda name, section, a: None})


def test_build_source_rejects_a_kind_without_builder(tmp_path):
    with pytest.raises(ConfigError, match="no builder for kind 'wiki'"):
        build_source(SourceSpec("alpha", "wiki", {}, None, "f"), app(tmp_path), builders={})


def test_accept_tools_takes_free_tools_and_names_taken_ones():
    taken = {"a_echo": "a"}
    assert accept_tools([FakeSource("b")], taken) == []
    assert taken == {"a_echo": "a", "b_echo": "b"}
    assert accept_tools([Echo("c", "a_echo")], taken) == ["a_echo"]
    assert taken == {"a_echo": "a", "b_echo": "b"}  # a source with a taken tool takes none of its tools


def test_accept_tools_is_all_or_nothing_for_the_given_sources():
    taken: dict[str, str] = {}
    assert accept_tools([FakeSource("a"), Echo("b", "a_echo"), FakeSource("c")], taken) == ["a_echo"]
    assert taken == {}



def spec(name, origin=None):
    return SourceSpec(name, "wiki", {}, None if origin is None else Path(origin), "f")


def build(name, section, a):
    """x fails to build; y offers the tool a_echo; any other name is a FakeSource."""
    if name == "x":
        raise RuntimeError("a message that might hold a value")
    return Echo(name, "a_echo") if name == "y" else FakeSource(name)


def test_build_sources_puts_own_first_and_reuses(tmp_path):
    kept = FakeSource("b")
    specs = [spec("a", "/s.toml"), spec("b"), spec("c")]
    sources, warnings = build_sources(
        specs, app(tmp_path), {"wiki": build}, reuse=lambda s: kept if s.name == "b" else None
    )
    assert list(sources) == ["b", "c", "a"] and warnings == []
    assert sources["b"] is kept


def test_build_sources_skips_derived_ones_with_a_warning(tmp_path, caplog):
    specs = [spec(name, "/s.toml") for name in ("x", "y", "memory")] + [spec("a")]
    with caplog.at_level(logging.WARNING):
        sources, warnings = build_sources(specs, app(tmp_path, search_all={"purpose": "p"}), {"wiki": build})
    assert list(sources) == ["a"]
    file = Path("/s.toml")
    assert warnings == [
        f"{file}: source 'x' skipped: RuntimeError",
        f"{file}: source 'y' skipped: tool 'a_echo' is offered by 'a'",
        f"{file}: source 'memory' skipped: memory_search_all takes that name",
    ]
    assert "building source x failed: RuntimeError" in caplog.text  # the class; its text only with log_queries
    assert "might hold a value" not in caplog.text


def test_build_sources_refuses_own_ones_that_fail(tmp_path):
    with pytest.raises(RuntimeError):
        build_sources([spec("x")], app(tmp_path), {"wiki": build})
    with pytest.raises(ConfigError, match="tool 'a_echo' is offered by both 'a' and 'y'"):
        build_sources([spec("a"), spec("y")], app(tmp_path), {"wiki": build})


def test_every_source_kind_has_its_model():
    assert set(source_models()) == set(_builders())
