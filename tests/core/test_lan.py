"""The hint for macOS's Local Network permission: when a source at a local address cannot be connected to."""

import pytest

from thalamus.core import lan


@pytest.mark.parametrize(
    "url",
    [
        "http://192.0.2.10:30007/mcp/x/",
        "http://10.0.0.5:9621",
        "https://172.16.3.4/",
        "http://169.254.10.1:8888",
        "http://hindsight.local:8888/mcp/x/",
        "http://[fe80::1]:8888/",
    ],
)
def test_local_addresses(url):
    assert lan.local_address(url)


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1:8888", "https://hindsight.example.org/mcp/x/", "http://8.8.8.8/", "http://hindsight:8888/", "nope"],
)
def test_other_addresses(url):
    assert not lan.local_address(url)


def _chained(outer: Exception, inner: BaseException) -> Exception:
    outer.__cause__ = inner
    return outer


def test_connect_error_found_in_the_chain():
    refused = _chained(RuntimeError("Client failed to connect"), _chained(Exception("ConnectError"), OSError(65, "x")))
    assert lan.connect_error(refused)
    assert lan.connect_error(ExceptionGroup("g", [ValueError("v"), ConnectionRefusedError()]))


def test_timeouts_and_other_errors_are_no_connect_error():
    assert not lan.connect_error(_chained(RuntimeError("slow"), TimeoutError()))
    assert not lan.connect_error(RuntimeError("HTTP 500"))


def test_applies_only_on_macos(monkeypatch):
    refused = _chained(RuntimeError("down"), ConnectionRefusedError())
    monkeypatch.setattr(lan.sys, "platform", "darwin")
    assert lan.applies("http://192.168.1.2:1", refused)
    assert not lan.applies("https://example.org", refused)
    assert not lan.applies("http://192.168.1.2:1", RuntimeError("HTTP 500"))
    monkeypatch.setattr(lan.sys, "platform", "linux")
    assert not lan.applies("http://192.168.1.2:1", refused)


def test_interpreter_is_the_running_python():
    assert lan.interpreter().startswith("python")
