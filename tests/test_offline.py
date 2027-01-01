"""Exercise the test-only network guard."""

from pathlib import Path
import runpy
import socket

from duckduckgo_search import DDGS
from duckduckgo_search.exceptions import DuckDuckGoSearchException
import primp
import pytest


@pytest.mark.parametrize("method", ["connect", "connect_ex"])
def test_outbound_connection_is_blocked(method):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
        with pytest.raises(RuntimeError, match="Network access is disabled"):
            getattr(client, method)(("127.0.0.1", 9))


def test_datagrams_and_dns_are_blocked():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        with pytest.raises(RuntimeError, match="Network access is disabled"):
            client.sendto(b"test", ("127.0.0.1", 9))
    with pytest.raises(RuntimeError, match="Network access is disabled"):
        socket.getaddrinfo("example.invalid", 80)
    with pytest.raises(RuntimeError, match="Network access is disabled"):
        socket.create_connection(("127.0.0.1", 9))


def test_in_process_socket_pair_is_allowed():
    left, right = socket.socketpair()
    with left, right:
        left.sendall(b"test")
        assert right.recv(4) == b"test"


def test_unmocked_provider_cannot_reach_native_transport(monkeypatch):
    transport_calls = []

    def sentinel(*args, **kwargs):
        transport_calls.append(True)
        raise AssertionError("Native transport was reached")

    monkeypatch.setattr(primp.Client, "request", sentinel)
    guard = runpy.run_path(str(Path(__file__).with_name("conftest.py")))
    try:
        with pytest.warns(RuntimeWarning, match="renamed"):
            provider = DDGS()
        with pytest.raises(DuckDuckGoSearchException, match="Network access is disabled during tests"):
            provider.text("synthetic query", max_results=1)
        assert not transport_calls
    finally:
        guard["pytest_unconfigure"]()
