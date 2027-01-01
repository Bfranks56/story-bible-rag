"""Prevent test code from making network connections."""

import socket

import primp
import pytest


def _blocked(*args, **kwargs):
    raise RuntimeError("Network access is disabled during tests")


def _internet_blocked(original):
    def guarded(sock, *args, **kwargs):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            return _blocked()
        return original(sock, *args, **kwargs)

    return guarded


_socket_patch = pytest.MonkeyPatch()
for _method in ("connect", "connect_ex", "send", "sendall", "sendto", "sendmsg"):
    if hasattr(socket.socket, _method):
        _socket_patch.setattr(
            socket.socket, _method, _internet_blocked(getattr(socket.socket, _method))
        )
_socket_patch.setattr(socket, "create_connection", _blocked)
for _resolver in ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr", "getnameinfo"):
    _socket_patch.setattr(socket, _resolver, _blocked)
_socket_patch.setattr(primp.Client, "request", _blocked)


def pytest_unconfigure():
    _socket_patch.undo()
