"""Fail-closed client for the local Unix-domain Catalog command signer."""
from __future__ import annotations

import socket
import struct

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from .envelope import MAX_ENVELOPE_BYTES


class SignerUnavailable(RuntimeError):
    """The isolated signer could not be reached."""


class SignerRejected(RuntimeError):
    """The isolated signer rejected a request."""


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        part = sock.recv(size - len(chunks))
        if not part:
            raise SignerUnavailable("signer closed the connection")
        chunks.extend(part)
    return bytes(chunks)


def request_signature(message: bytes, *, timeout: float = 2.0) -> bytes:
    """Request one detached signature; never falls back to an in-process key."""
    if not isinstance(message, bytes) or not 1 <= len(message) <= MAX_ENVELOPE_BYTES:
        raise ValueError("signed command envelope is outside the allowed size")
    path = getattr(settings, "CATALOG_SIGNER_SOCKET_PATH", None)
    if not isinstance(path, str) or not path:
        raise ImproperlyConfigured("CATALOG_SIGNER_SOCKET_PATH must identify the isolated signer socket")
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.settimeout(timeout)
    try:
        client.connect(path)
        client.sendall(struct.pack("!I", len(message)) + message)
        response = _recv_exact(client, 65)
    except (OSError, TimeoutError) as exc:
        raise SignerUnavailable("isolated Catalog signer is unavailable") from exc
    finally:
        client.close()
    if response[0] != 0:
        raise SignerRejected("isolated Catalog signer rejected the command")
    signature = response[1:]
    if len(signature) != 64:
        raise SignerRejected("isolated Catalog signer returned an invalid signature")
    return signature
