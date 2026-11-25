import re
import tomllib
from pathlib import Path

from thalamus.core.config import load_config
from thalamus.core.registry import _builders
from thalamus.core.resolve import read_includes, resolve
from thalamus.core.search_all import SearchAllConfig
from thalamus.core.semantic import SemanticConfig
from thalamus.sources.hindsight.config import HindsightConfig
from thalamus.sources.lightrag.config import LightRagConfig
from thalamus.sources.wiki.config import WikiConfig

EXAMPLE = Path(__file__).parents[1] / "config.example.toml"
PLACEHOLDER = "replace-with-the-hash-from-thalamus-token-new"

MODELS = {"hindsight": HindsightConfig, "wiki": WikiConfig, "lightrag": LightRagConfig}  # source kind -> its section
# "# key = value" and "# [table]" lose their "# "; prose (and a key's continuation lines) stays a comment.
COMMENTED_KEY = re.compile(r"^# ?(\[[a-z_.]+\]|[a-z_]+ = .*)$")
# What still looks like a commented key or table after the substitution: one COMMENTED_KEY missed.
MISSED_KEY = re.compile(r"^#\s*([a-z_][a-z0-9_]*\s*=|\[[a-z0-9_.]+\]\s*$)")


def write_with_hashes(tmp_path, text):
    """`text` written to a file, each client's placeholder hash (rejected on purpose) replaced by its own."""
    assert PLACEHOLDER in text
    parts = text.split(PLACEHOLDER)
    text = "".join(part + (f"{n:064x}" if n < len(parts) - 1 else "") for n, part in enumerate(parts))
    path = tmp_path / "thalamus.toml"
    path.write_text(text, encoding="utf-8")
    return path


def example(tmp_path):
    """The example config, loaded with real-looking hashes."""
    return load_config(write_with_hashes(tmp_path, EXAMPLE.read_text(encoding="utf-8")), env={})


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


def test_example_loads_with_every_commented_key_enabled(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))  # `~` of the include: never the real spine.toml of this machine
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    lines = EXAMPLE.read_text(encoding="utf-8").splitlines()
    text = "\n".join(COMMENTED_KEY.sub(r"\1", line) for line in lines)
    assert [line for line in text.splitlines() if MISSED_KEY.match(line)] == []
    path = write_with_hashes(tmp_path, text)
    config = load_config(path, env={})
    assert config.include == (tmp_path.resolve() / "Library/Application Support/spine/spine.toml",)
    included, include_warnings = read_includes(config, {})
    resolved = resolve(config, included)
    assert {spec.name for spec in resolved.specs} == {"facts_wiki", "hindsight", "agent_wiki", "stories"}
    for spec in resolved.specs:
        MODELS[spec.kind](**spec.section)
    raw = tomllib.loads(text)
    SemanticConfig(**raw["semantic"])
    SearchAllConfig(**raw["search_all"])
    assert config.server.name == "thalamus"
    assert set(config.clients["hermes"].write) == {"facts_wiki", "agent_wiki"}
    assert include_warnings == [f"included file not found: {config.include[0]}"]  # Spine not installed here
    assert resolved.warnings == ("source 'team_homelab': override without a source: no included source has that name",)
