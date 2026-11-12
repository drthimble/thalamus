import pytest

SCHEMA = """
base = 1
ignore = ["skill/**", "_*.md"]
max_age_days = 365

[frontmatter]
type = "object"
required = ["type", "updated"]
additionalProperties = false
[frontmatter.properties]
type = { enum = ["fact", "plant"] }
updated = { type = "string", format = "date" }
status = { enum = ["draft", "stable"] }

[types.fact]
paths = ["**"]

[types.plant]
paths = ["garden/**"]
sections = ["Facts"]
keys = ["Lage"]
"""


def fm(type_="fact", updated="2026-06-03"):
    return f"---\ntype: {type_}\nupdated: {updated}\n---\n"


PAGES = {
    "wiki-schema.toml": SCHEMA,
    "README.md": "# Wiki\n\n- [Ports](homelab/ports.md)\n- [Garden](garden/README.md)\n",
    "garden/README.md": "# Garden\n\n- [Lavendel](lavendel.md)\n",
    "garden/lavendel.md": fm("plant") + "# Lavendel\n\n## Facts\n- **Lage**: sonnig\n",
    "homelab/ports.md": fm() + "# Ports\n\nSee [host](host.md).\n",
    "homelab/host.md": fm() + "# Host\n\nTODO\n",
    "skill/SKILL.md": "no title, [broken](nope.md), [host](../homelab/host.md)\n",
    "_template.md": "# <Title>\n",
}


@pytest.fixture
def wiki(empty_remote):
    """A wiki work tree (`work`) with PAGES written, nothing committed: `Remote` from tests/sources/wiki/conftest.py."""
    empty_remote.write(PAGES)
    return empty_remote
