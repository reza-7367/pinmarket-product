"""Standalone Unix-socket Ed25519 signer.

Run under a dedicated non-human OS identity. The seed is read only by this
process from a signer-owned 0600 file. Web workers authenticate by kernel
SO_PEERCRED UID; no network listener or Django settings are loaded here.
"""
from __future__ import annotations

import argparse
import os
import signal
import socket
import stat
import struct
import threading
from pathlib import Path

from .envelope import decode
from .product_payload import decode_product_create_payload
from .signing import Ed25519CommandSigner, SignerConfigurationError

_FRAME = struct.Struct("!I")
_PEER = struct.Struct("3i")
_MAX_SIGNER_REQUEST_BYTES = 4096
_MAX_CONCURRENT_SIGN_REQUESTS = 16


def _recv_exact(conn: socket.socket, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = conn.recv(size - len(data))
        if not chunk:
            raise ValueError("incomplete signer request")
        data.extend(chunk)
    return bytes(data)


def _validate_envelope(message: bytes, signer: Ed25519CommandSigner) -> None:
    envelope = decode(message)
    if (
        envelope.key_id != signer.key_id
        or envelope.operation != "PRODUCT_CREATE"
        or envelope.actor_type != "USER"
        or envelope.target is None
        or envelope.target[0] != "CATEGORY"
        or envelope.payload_schema_version != 1
        or len(envelope.payload) != 16
    ):
        raise ValueError("unsupported signer operation")
    decode_product_create_payload(envelope.payload)


class UnixCommandSigner:
    def __init__(
        self, *, socket_path: str, seed_file: str, key_id: str,
        allowed_uid: int, allowed_gid: int, socket_mode: int = 0o660,
    ):
        if not hasattr(socket, "SO_PEERCRED"):
            raise RuntimeError("Linux SO_PEERCRED is required for signer peer authentication")
        if allowed_uid == os.geteuid():
            raise RuntimeError("signer and web-worker OS identities must be different")
        if socket_mode != 0o660:
            raise ValueError("signer socket mode must be exactly 0660")
        if allowed_uid < 0 or allowed_gid < 0:
            raise ValueError("signer peer UID/GID must be non-negative")
        self.socket_path = socket_path
        self.allowed_uid = allowed_uid
        self.allowed_gid = allowed_gid
        self.socket_mode = socket_mode
        self.signer = Ed25519CommandSigner.from_seed_file(key_id=key_id, path=seed_file)
        self.server: socket.socket | None = None
        self._stop = threading.Event()
        self._slots = threading.BoundedSemaphore(_MAX_CONCURRENT_SIGN_REQUESTS)

    def open(self) -> None:
        path = Path(self.socket_path)
        info = os.stat(path.parent, follow_symlinks=False)
        if not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o022 or info.st_uid not in (os.geteuid(), 0):
            raise RuntimeError("signer socket directory must be a non-world-writable directory")
        try:
            old = os.lstat(self.socket_path)
        except FileNotFoundError:
            old = None
        if old is not None:
            if not stat.S_ISSOCK(old.st_mode) or old.st_uid != os.geteuid():
                raise RuntimeError("refusing to replace an unexpected signer socket path")
            os.unlink(self.socket_path)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(self.socket_path)
        os.chown(self.socket_path, os.geteuid(), self.allowed_gid)
        os.chmod(self.socket_path, self.socket_mode)
        server.listen(32)
        server.settimeout(0.5)
        self.server = server

    def _handle(self, conn: socket.socket) -> None:
        conn.settimeout(5.0)
        try:
            raw = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _PEER.size)
            _pid, uid, _gid = _PEER.unpack(raw)
            if uid != self.allowed_uid:
                raise PermissionError("unauthorized signer peer")
            size = _FRAME.unpack(_recv_exact(conn, _FRAME.size))[0]
            if not 1 <= size <= _MAX_SIGNER_REQUEST_BYTES:
                raise ValueError("invalid signer request size")
            message = _recv_exact(conn, size)
            _validate_envelope(message, self.signer)
            signature = self.signer.sign_product_create(decode(message))[1]
            conn.sendall(b"\x00" + signature)
        except Exception:
            try:
                conn.sendall(b"\x01" + bytes(64))
            except OSError:
                pass
        finally:
            conn.close()

    def serve_forever(self) -> None:
        if self.server is None:
            self.open()
        assert self.server is not None
        try:
            while not self._stop.is_set():
                try:
                    conn, _ = self.server.accept()
                except socket.timeout:
                    continue
                if not self._slots.acquire(blocking=False):
                    conn.close()
                    continue
                def serve(connection):
                    try:
                        self._handle(connection)
                    finally:
                        self._slots.release()
                threading.Thread(target=serve, args=(conn,), daemon=True).start()
        finally:
            self.close()

    def close(self) -> None:
        self._stop.set()
        if self.server is not None:
            self.server.close()
            self.server = None
        try:
            info = os.lstat(self.socket_path)
            if stat.S_ISSOCK(info.st_mode) and info.st_uid == os.geteuid():
                os.unlink(self.socket_path)
        except FileNotFoundError:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Dedicated Catalog Product-create command signer")
    parser.add_argument("--socket-path", required=True)
    parser.add_argument("--seed-file", required=True)
    parser.add_argument("--key-id", required=True)
    parser.add_argument("--allowed-uid", required=True, type=int)
    parser.add_argument("--allowed-gid", required=True, type=int)
    parser.add_argument("--socket-mode", default="0660")
    args = parser.parse_args()
    try:
        service = UnixCommandSigner(
            socket_path=args.socket_path, seed_file=args.seed_file, key_id=args.key_id,
            allowed_uid=args.allowed_uid, allowed_gid=args.allowed_gid,
            socket_mode=int(args.socket_mode, 8),
        )
        def stop(_signum, _frame):
            service._stop.set()
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        service.serve_forever()
    except (OSError, ValueError, RuntimeError, SignerConfigurationError) as exc:
        raise SystemExit(f"Catalog signer failed closed: {type(exc).__name__}") from exc


if __name__ == "__main__":
    main()
