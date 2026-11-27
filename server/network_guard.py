"""Process-wide guard blocking outbound non-loopback network traffic.

Allows local loopback communication (127.0.0.0/8, ::1, localhost) and local
socket binds (0.0.0.0, ::) while rejecting external DNS lookups and outbound
TCP/UDP connections to LAN or internet addresses.
"""
from __future__ import annotations

import ipaddress
import socket
import threading

_lock = threading.Lock()
_installed = False


def is_loopback_host(host: str | bytes | None) -> bool:
    if host is None:
        return False
    if isinstance(host, bytes):
        try:
            host = host.decode("ascii")
        except UnicodeDecodeError:
            return False
    text = host.strip()
    if not text:
        return False
    if text.lower() == "localhost":
        return True
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    if "%" in text:
        text = text.split("%", 1)[0]
    try:
        return ipaddress.ip_address(text).is_loopback
    except ValueError:
        return False


def _is_ip_family(family: int) -> bool:
    return family in (socket.AF_INET, socket.AF_INET6)


def _check_address(family: int, address: object) -> None:
    if not _is_ip_family(family) or not isinstance(address, tuple) or not address:
        return
    host = address[0]
    if not is_loopback_host(host):
        raise PermissionError(f"Outbound non-loopback network traffic blocked: {host!r}")


def install() -> bool:
    """Install the socket-level outbound internet guard (idempotent)."""
    global _installed
    with _lock:
        if _installed:
            return False

        orig_connect = socket.socket.connect
        orig_connect_ex = socket.socket.connect_ex
        orig_sendto = socket.socket.sendto
        orig_sendmsg = getattr(socket.socket, "sendmsg", None)
        orig_getaddrinfo = socket.getaddrinfo

        def guarded_connect(self: socket.socket, address: object):
            _check_address(self.family, address)
            return orig_connect(self, address)

        def guarded_connect_ex(self: socket.socket, address: object):
            _check_address(self.family, address)
            return orig_connect_ex(self, address)

        def guarded_sendto(self: socket.socket, data, *args):
            if len(args) == 1:
                address = args[0]
            elif len(args) == 2:
                address = args[1]
            else:
                address = None
            if address is not None:
                _check_address(self.family, address)
            return orig_sendto(self, data, *args)

        def guarded_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
            passive = bool(flags & socket.AI_PASSIVE)
            if not (passive or host in (None, "", "0.0.0.0", "::", b"", b"0.0.0.0", b"::") or is_loopback_host(host)):
                raise PermissionError(f"Outbound DNS/address resolution blocked: {host!r}")
            return orig_getaddrinfo(host, port, family, type, proto, flags)

        socket.socket.connect = guarded_connect
        socket.socket.connect_ex = guarded_connect_ex
        socket.socket.sendto = guarded_sendto
        if orig_sendmsg is not None:
            def guarded_sendmsg(self: socket.socket, buffers, ancdata=(), flags=0, address=None):
                if address is not None:
                    _check_address(self.family, address)
                return orig_sendmsg(self, buffers, ancdata, flags, address)

            socket.socket.sendmsg = guarded_sendmsg
        socket.getaddrinfo = guarded_getaddrinfo

        _installed = True
        return True


def is_installed() -> bool:
    return _installed
