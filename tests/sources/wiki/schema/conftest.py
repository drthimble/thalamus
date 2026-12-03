import pytest

SCHEMA = """
base = 1
ignore = ["skill/**", "_*.md", "_templates/**"]
max_age_days = 365

[frontmatter]
type = "object"
required = ["updated"]
additionalProperties = false
[frontmatter.properties]
author = { type = "string" }
updated = { type = "string", format = "date" }
status = { enum = ["draft", "stable"] }
template = { type = "string" }
stale_after = { oneOf = [{ type = "integer", minimum = 1 }, { const = "never" }] }
"""


def fm(updated="2026-06-03", template=None):
    line = f"template: {template}\n" if template else ""
    return f"---\nauthor: Ada\nupdated: {updated}\n{line}---\n"


PAGES = {
    "wiki-schema.toml": SCHEMA,
    "README.md": "# Wiki\n\n- [Ports](homelab/ports.md)\n- [Garden](garden/README.md)\n",
    "garden/README.md": "# Garden\n\n- [Lavendel](lavendel.md)\n",
    "garden/lavendel.md": fm(template="plant") + "# Lavendel\n\n## Facts\n- **Lage**: sonnig\n",
    "homelab/ports.md": fm() + "# Ports\n\nSee [host](host.md).\n",
    "homelab/host.md": fm() + "# Host\n\nTODO\n",
    "skill/SKILL.md": "no title, [broken](nope.md), [host](../homelab/host.md)\n",
    "_template.md": "# <Title>\n",
    "_templates/plant.md": "---\nstale_after: 730\n---\n# <Pflanze>\n\n## Facts\n- **Lage**: <sonnig>\n",
}


@pytest.fixture
def wiki(empty_remote):
    """A wiki work tree (`work`) with PAGES written, nothing committed: `Remote` from tests/sources/wiki/conftest.py."""
    empty_remote.write(PAGES)
    return empty_remote
