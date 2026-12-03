"""Test-only network guard (ADR 0008 §9). Loaded by any Python whose PYTHONPATH contains this
directory; active only with BABELITH_TEST_NO_NETWORK=1. Every connection that is not loopback
or a local socket fails, in the core and in the engine runtimes."""

import ipaddress
import os
import socket

if os.environ.get("BABELITH_TEST_NO_NETWORK") == "1":
    _connect = socket.socket.connect
    _connect_ex = socket.socket.connect_ex

    def _allowed(address: object) -> bool:
        if isinstance(address, (str, bytes)):  # AF_UNIX path
            return True
        host = address[0] if isinstance(address, tuple) and address else None
        if host in ("localhost", ""):
            return True
        try:
            return ipaddress.ip_address(str(host).split("%")[0]).is_loopback
        except ValueError:
            return False

    def _guard(address: object) -> None:
        if not _allowed(address):
            raise OSError(f"network blocked by test: {address!r}")

    def connect(self: socket.socket, address: object) -> None:  # type: ignore[override]
        _guard(address)
        _connect(self, address)  # type: ignore[arg-type]

    def connect_ex(self: socket.socket, address: object) -> int:  # type: ignore[override]
        _guard(address)
        return _connect_ex(self, address)  # type: ignore[arg-type]

    socket.socket.connect = connect  # type: ignore[method-assign]
    socket.socket.connect_ex = connect_ex  # type: ignore[method-assign]
