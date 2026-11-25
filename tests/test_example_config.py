import tomllib
from pathlib import Path

from knowledge_proxy.core.config import load_config
from knowledge_proxy.core.registry import _builders
from knowledge_proxy.core.resolve import resolve
from knowledge_proxy.core.search_all import SearchAllConfig
from knowledge_proxy.core.semantic import SemanticConfig
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.lightrag.config import LightRagConfig
from knowledge_proxy.sources.wiki.config import WikiConfig

EXAMPLE = Path(__file__).parents[1] / "config.example.toml"
PLACEHOLDER = "replace-with-the-hash-from-kp-token-new"

MODELS = {"hindsight": HindsightConfig, "wiki": WikiConfig, "lightrag": LightRagConfig}  # source kind -> its section


def example(tmp_path):
    """The example config, loaded; each client's placeholder hash (rejected on purpose) replaced by its own."""
    text = EXAMPLE.read_text(encoding="utf-8")
    assert PLACEHOLDER in text
    parts = text.split(PLACEHOLDER)
    text = "".join(part + (f"{n:064x}" if n < len(parts) - 1 else "") for n, part in enumerate(parts))
    path = tmp_path / "kp.toml"
    path.write_text(text, encoding="utf-8")
    return load_config(path, env={})


def test_every_source_kind_has_its_model_here():
    assert set(MODELS) == set(_builders())  # a new kind in the registry needs its model above


def test_example_config_resolves(tmp_path):
    resolved = resolve(example(tmp_path), [])
    assert [spec.name for spec in resolved.specs] == ["facts_wiki", "hindsight", "stories"]
    assert resolved.warnings == ()
    for spec in resolved.specs:  # every resolved section against the model its builder validates it with
        MODELS[spec.kind](**spec.section)


def test_example_config_sections_are_valid(tmp_path):
    config = example(tmp_path)
    assert config.include == ()  # commented out: the example runs without Spine
    raw = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))
    SemanticConfig(**raw["semantic"])
    SearchAllConfig(**raw["search_all"])
    assert set(config.clients) == {"hermes", "desktop"}
    names = {spec.name for spec in resolve(config, []).specs}
    for client in config.clients.values():
        assert client.read
        assert set(client.read) - {"@all", "@included"} <= names  # no typo in an example right
    assert config.clients["desktop"].wait == 40.0
