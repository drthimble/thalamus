import pytest

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import AppConfig, ConfigError, ServerConfig
from knowledge_proxy.core.envelope import Trust
from knowledge_proxy.core.registry import build_sources, offered_scopes
from knowledge_proxy.core.source import FakeSource, Source


def app(tmp_path, sources):
    return AppConfig(server=ServerConfig(), clients={}, sources=sources, data_dir=tmp_path)


async def test_fake_source_echo():
    src = FakeSource("alpha")
    cap = src.capabilities()[0]
    assert (cap.name, cap.scope) == ("alpha_echo", "alpha:read")
    env = await cap.handler(text="hi")
    assert env.source == "alpha"
    assert env.trust is Trust.CURATED
    assert env.items[0].content == "hi"
    assert isinstance(src, Source)


def test_build_sources_uses_builders(tmp_path):
    cfg = app(tmp_path, {"alpha": {"type": "fake"}, "beta": {"type": "fake"}})
    sources = build_sources(cfg, builders={"fake": lambda name, section, a: FakeSource(name)})
    assert [s.name for s in sources] == ["alpha", "beta"]
    assert offered_scopes(sources) == {"alpha:read", "beta:read"}


def test_unknown_type_is_rejected(tmp_path):
    with pytest.raises(ConfigError) as exc:
        build_sources(app(tmp_path, {"x": {"type": "nope"}}), builders={})
    assert "unknown type 'nope'" in str(exc.value)


def test_builder_receives_name_section_and_app(tmp_path):
    seen = []

    def builder(name, section, a):
        seen.append((name, section, a))
        return FakeSource(name)

    cfg = app(tmp_path, {"alpha": {"type": "fake", "x": 1}})
    build_sources(cfg, builders={"fake": builder})
    assert seen == [("alpha", {"type": "fake", "x": 1}, cfg)]


def test_mismatched_source_is_rejected(tmp_path):
    cfg = app(tmp_path, {"alpha": {"type": "fake"}})
    with pytest.raises(ConfigError) as exc:
        build_sources(cfg, builders={"fake": lambda name, section, a: FakeSource("other")})
    assert "mismatched source" in str(exc.value)
    with pytest.raises(ConfigError):
        build_sources(cfg, builders={"fake": lambda name, section, a: None})


def test_colliding_tool_names_are_rejected(tmp_path):
    class Echo(FakeSource):
        def capabilities(self):
            handler = super().capabilities()[0].handler
            return [Capability("a_b_echo", "Echo.", f"{self.name}:read", handler)]

    cfg = app(tmp_path, {"a": {"type": "fake"}, "a_b": {"type": "fake"}})
    with pytest.raises(ConfigError) as exc:
        build_sources(cfg, builders={"fake": lambda name, section, a: Echo(name)})
    assert "'a_b_echo' is offered by both 'a' and 'a_b'" in str(exc.value)


def test_non_string_type_is_rejected(tmp_path):
    with pytest.raises(ConfigError):
        build_sources(app(tmp_path, {"x": {"type": ["a"]}}), builders={})


def test_no_sources(tmp_path):
    assert build_sources(app(tmp_path, {}), builders={}) == []
    assert offered_scopes([]) == set()
