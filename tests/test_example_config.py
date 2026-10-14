import tomllib
from pathlib import Path

from knowledge_proxy.core.config import ClientConfig, ServerConfig
from knowledge_proxy.core.search_all import SearchAllConfig
from knowledge_proxy.core.semantic import SemanticConfig
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.lightrag.config import LightRagConfig
from knowledge_proxy.sources.wiki.config import WikiConfig

EXAMPLE = Path(__file__).parents[1] / "config.example.toml"


def test_example_config_sections_are_valid():
    raw = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert set(raw) <= {"server", "clients", "sources", "semantic", "search_all"}
    ServerConfig(**raw["server"])
    HindsightConfig(**raw["sources"]["hindsight"])
    WikiConfig(**raw["sources"]["facts_wiki"])
    LightRagConfig(**raw["sources"]["stories"])
    SemanticConfig(**raw["semantic"])
    SearchAllConfig(**raw["search_all"])
    assert all(c["scopes"] for c in raw["clients"].values())
    readers = {scope for c in raw["clients"].values() for scope in c["scopes"]}
    assert {f"{name}:read" for name in raw["sources"]} <= readers  # no example source without a client
    for c in raw["clients"].values():
        # the placeholder hash is rejected on purpose; check the rest of the section
        ClientConfig(**{**c, "token_sha256": "0" * 64})
