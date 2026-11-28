"""The hint for macOS's Local Network permission: when a source at a local address cannot be connected to."""

import errno
import ssl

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
    [
        "http://127.0.0.1:8888",
        "https://hindsight.example.org/mcp/x/",
        "http://8.8.8.8/",
        "http://hindsight:8888/",
        "nope",
    ],
)
def test_other_addresses(url):
    assert not lan.local_address(url)


def _chained(outer: Exception, inner: BaseException) -> Exception:
    outer.__cause__ = inner
    return outer


def _no_route() -> OSError:
    return OSError(errno.EHOSTUNREACH, "No route to host")


def test_no_route_found_in_the_chain():
    # Hindsight's chain: RuntimeError <- httpx2.ConnectError <- OSError("All connection attempts failed") <- errno
    inner = _chained(OSError("All connection attempts failed"), _no_route())
    outer = _chained(RuntimeError("Client failed to connect"), inner)
    assert lan.connect_error(outer)
    assert lan.connect_error(ExceptionGroup("g", [ValueError("v"), _no_route()]))
    assert lan.connect_error(_chained(RuntimeError("x"), OSError(errno.ENETUNREACH, "Network is unreachable")))


def test_reached_hosts_and_timeouts_are_no_hint():
    assert not lan.connect_error(_chained(RuntimeError("down"), ConnectionRefusedError()))  # service stopped
    assert not lan.connect_error(_chained(RuntimeError("tls"), ssl.SSLCertVerificationError()))
    assert not lan.connect_error(_chained(RuntimeError("slow"), TimeoutError()))
    assert not lan.connect_error(RuntimeError("HTTP 500"))


def test_applies_only_on_macos(monkeypatch):
    blocked = _chained(RuntimeError("down"), _no_route())
    monkeypatch.setattr(lan, "MACOS", True)
    assert lan.applies("http://192.168.1.2:1", blocked)
    assert not lan.applies("https://example.org", blocked)
    assert not lan.applies("http://192.168.1.2:1", RuntimeError("HTTP 500"))
    monkeypatch.setattr(lan, "MACOS", False)
    assert not lan.applies("http://192.168.1.2:1", blocked)


def test_interpreter_is_the_running_python():
    assert lan.interpreter().startswith("python")
