"""Exercise the test-only network guard."""

import socket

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
