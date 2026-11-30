"""Ed25519 primitives for the isolated Catalog command-signer process.

The web application must never load private key material. Production loading is
restricted to a protected regular file owned by the signer OS identity.
"""
from __future__ import annotations

import os
import stat

from nacl.signing import SigningKey

from .envelope import Envelope, encode


class SignerConfigurationError(RuntimeError):
    """The signer key file or key identity is not safe to use."""


class Ed25519CommandSigner:
    __slots__ = ("key_id", "_signing_key")

    def __init__(self, *, key_id: str, seed: bytes):
        if not isinstance(seed, bytes) or len(seed) != 32:
            raise ValueError("Ed25519 private seed must be exactly 32 bytes")
        if not isinstance(key_id, str) or not key_id:
            raise ValueError("signing key ID is required")
        self.key_id = key_id
        self._signing_key = SigningKey(seed)

    @classmethod
    def from_seed_file(cls, *, key_id: str, path: str) -> "Ed25519CommandSigner":
        """Load one raw 32-byte seed from a non-symlink, signer-owned 0600 file."""
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        try:
            fd = os.open(path, flags)
        except OSError as exc:
            raise SignerConfigurationError("signer seed file cannot be opened safely") from exc
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise SignerConfigurationError("signer seed must be a regular file")
            if info.st_uid != os.geteuid():
                raise SignerConfigurationError("signer seed file must be owned by the signer identity")
            if info.st_nlink != 1:
                raise SignerConfigurationError("signer seed file must not have additional hard links")
            if stat.S_IMODE(info.st_mode) & 0o077:
                raise SignerConfigurationError("signer seed file permissions must exclude group and other access")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                seed = stream.read(33)
            if len(seed) != 32:
                raise SignerConfigurationError("signer seed file must contain exactly 32 raw bytes")
        finally:
            os.close(fd)
        try:
            return cls(key_id=key_id, seed=seed)
        except ValueError as exc:
            raise SignerConfigurationError("signer key identity is invalid") from exc

    @property
    def public_key(self) -> bytes:
        """Public Ed25519 verification key; safe to provision in PostgreSQL."""
        return bytes(self._signing_key.verify_key)

    def _sign_envelope(self, envelope: Envelope) -> tuple[bytes, bytes]:
        """Low-level signing primitive for offline tools and the isolated daemon only."""
        message = encode(envelope)
        return message, self._signing_key.sign(message).signature

    def sign_product_create(self, envelope: Envelope) -> tuple[bytes, bytes]:
        """Sign only the fixed Product-create command contract."""
        if (
            envelope.operation != "PRODUCT_CREATE"
            or envelope.actor_type != "USER"
            or envelope.target is None
            or envelope.target[0] != "CATEGORY"
            or envelope.payload_schema_version != 1
            or envelope.key_id != self.key_id
        ):
            raise ValueError("signer accepts only its own v1 USER Product-create envelope")
        return self._sign_envelope(envelope)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(key_id={self.key_id!r}, private_seed=<redacted>)"
