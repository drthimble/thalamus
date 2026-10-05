import tomllib
from pathlib import Path

from knowledge_proxy.core.config import ClientConfig, ServerConfig
from knowledge_proxy.sources.hindsight.config import HindsightConfig

EXAMPLE = Path(__file__).parents[1] / "config.example.toml"


def test_example_config_sections_are_valid():
    raw = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert set(raw) <= {"server", "clients", "sources"}
    ServerConfig(**raw["server"])
    HindsightConfig(**raw["sources"]["hindsight"])
    assert all(c["scopes"] for c in raw["clients"].values())
    for c in raw["clients"].values():
        # the placeholder hash is rejected on purpose; check the rest of the section
        ClientConfig(**{**c, "token_sha256": "0" * 64})
