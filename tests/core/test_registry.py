import pytest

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
