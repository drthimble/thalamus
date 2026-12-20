import re
import tomllib
from pathlib import Path

import pytest

from thalamus.core.access import hash_token
from thalamus.core.config import ConfigError
from thalamus.experimental.systemone_proxy.config import SystemOneProxyConfig, proxy_settings

EXAMPLE = Path(__file__).parents[3] / "thalamus.toml.example"
BASE = {"upstream_url": "https://llm.example.com", "upstream_model": "m", "clients": {"a": hash_token("a")}}


def test_the_example_section_is_valid():
    """The commented-out [experimental.systemone_proxy] of thalamus.toml.example, enabled, with a real-looking hash."""
    text = EXAMPLE.read_text(encoding="utf-8")
    block = text[text.index("# [experimental.systemone_proxy]") :].splitlines()[1:]
    lines = [re.sub(r"^# ?", "", line) for line in block if re.match(r"^# ?[a-z_]+ = ", line)]
    raw = tomllib.loads("\n".join(lines).replace("replace-with-the-hash-from-thalamus-token-new", "0" * 64))
    assert set(raw) == set(SystemOneProxyConfig.model_fields) - {"upstream_token_env"}  # every key shown
    SystemOneProxyConfig(**raw)


@pytest.mark.parametrize("url", ["https://llm.example.com/?key=s", "https://llm.example.com/#x", "https://u:p@h.x"])
def test_the_upstream_url_is_a_bare_base(url):
    with pytest.raises(ConfigError, match="upstream_url"):
        proxy_settings({**BASE, "upstream_url": url})


def test_two_clients_may_not_share_a_token():
    with pytest.raises(ConfigError, match="share a token hash"):
        proxy_settings({**BASE, "clients": {"a": hash_token("x"), "b": hash_token("x")}})


def test_the_endpoint_appends_the_path():
    assert proxy_settings({**BASE, "upstream_url": "https://h.x/base/"}).endpoint == "https://h.x/base/v1/systemone"
