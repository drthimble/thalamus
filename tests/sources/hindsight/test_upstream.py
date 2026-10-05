import pytest

from knowledge_proxy.core.envelope import Trust
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream


def test_config_defaults_and_durations():
    cfg = HindsightConfig(
        type="hindsight", purpose="p", url="http://h/mcp/", timeout="10s", explore={"timeout": "45s"}
    )
    assert cfg.trust is Trust.CONVERSATIONAL
    assert cfg.timeout == 10.0
    assert cfg.explore.timeout == 45.0
    assert cfg.explore.followup_budget == "mid"
    assert cfg.drift_check_interval == 3600.0


def test_config_rejects_unknown_keys():
    with pytest.raises(Exception):
        HindsightConfig(type="hindsight", purpose="p", url="u", tokn_env="X")


async def test_call_returns_payload_and_sends_only_own_token(hindsight_server):
    url, state = await hindsight_server()
    upstream = HindsightUpstream(url, "UPSTREAM-SECRET", 5.0)
    data = await upstream.call("recall", {"query": "q", "budget": "low"})
    assert data["results"][0]["id"] == "m-q"
    assert state["headers"][-1]["authorization"] == "Bearer UPSTREAM-SECRET"


async def test_error_field_becomes_source_error(hindsight_server):
    url, _ = await hindsight_server(fail_recall=True)
    with pytest.raises(SourceError) as exc:
        await HindsightUpstream(url, "t", 5.0).call("recall", {"query": "q"})
    assert "recall exploded" in str(exc.value)


async def test_unreachable_upstream_raises_source_error():
    with pytest.raises(SourceError) as exc:
        await HindsightUpstream("http://127.0.0.1:9/mcp", "t", 2.0).call("recall", {"query": "q"})
    assert "127.0.0.1" not in str(exc.value)


async def test_contract_lists_tools_and_version(hindsight_server):
    url, _ = await hindsight_server()
    contract = await HindsightUpstream(url, "t", 5.0).contract()
    assert contract["server_version"] == "0.10.2"
    assert set(contract["tools"]) == {"recall", "reflect"}
    recall = contract["tools"]["recall"]
    assert recall["description"] == "Search memories."
    assert "query" in recall["input_schema"]["properties"]
    assert recall["annotations"]["read_only_hint"] is True
