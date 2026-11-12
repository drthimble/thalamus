import tomllib
from pathlib import Path

from knowledge_proxy.core.config import ClientConfig, ServerConfig
from knowledge_proxy.core.registry import _builders
from knowledge_proxy.core.search_all import SearchAllConfig
from knowledge_proxy.core.semantic import SemanticConfig
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.lightrag.config import LightRagConfig
from knowledge_proxy.sources.wiki.config import WikiConfig

EXAMPLE = Path(__file__).parents[1] / "config.example.toml"

MODELS = {"hindsight": HindsightConfig, "wiki": WikiConfig, "lightrag": LightRagConfig}  # source type -> its section


def test_every_source_type_has_its_model_here():
    assert set(MODELS) == set(_builders())  # a new type in the registry needs its model above


def test_example_config_sections_are_valid():
    raw = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert set(raw) <= {"server", "clients", "sources", "semantic", "search_all"}
    ServerConfig(**raw["server"])
    for section in raw["sources"].values():  # every example source against the model of its type
        MODELS[section["type"]](**section)
    SemanticConfig(**raw["semantic"])
    SearchAllConfig(**raw["search_all"])
    assert all(c["scopes"] for c in raw["clients"].values())
    readers = {scope for c in raw["clients"].values() for scope in c["scopes"]}
    assert {f"{name}:read" for name in raw["sources"]} <= readers  # no example source without a client
    for c in raw["clients"].values():
        # the placeholder hash is rejected on purpose; check the rest of the section
        ClientConfig(**{**c, "token_sha256": "0" * 64})
