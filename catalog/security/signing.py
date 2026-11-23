"""Application-side Ed25519 signer for fixed Catalog command envelopes.

Private key material is loaded from process configuration only; it is never
read from or written to PostgreSQL.
"""
from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from nacl.signing import SigningKey

from .envelope import Envelope, encode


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
    def from_settings(cls) -> "Ed25519CommandSigner":
        key_id = getattr(settings, "CATALOG_SIGNING_KEY_ID", None)
        seed_hex = getattr(settings, "CATALOG_SIGNING_PRIVATE_KEY_HEX", None)
        if not key_id or not seed_hex:
            raise ImproperlyConfigured(
                "Catalog signed writes require CATALOG_SIGNING_KEY_ID and "
                "CATALOG_SIGNING_PRIVATE_KEY_HEX in the application secret environment"
            )
        if not isinstance(seed_hex, str) or len(seed_hex) != 64:
            raise ImproperlyConfigured(
                "CATALOG_SIGNING_PRIVATE_KEY_HEX must contain exactly 64 hexadecimal characters"
            )
        try:
            seed = bytes.fromhex(seed_hex)
        except ValueError as exc:
            raise ImproperlyConfigured(
                "CATALOG_SIGNING_PRIVATE_KEY_HEX is not valid hexadecimal"
            ) from exc
        try:
            return cls(key_id=key_id, seed=seed)
        except ValueError as exc:
            raise ImproperlyConfigured(str(exc)) from exc

    @property
    def public_key(self) -> bytes:
        """Public Ed25519 verification key; safe to provision in PostgreSQL."""
        return bytes(self._signing_key.verify_key)

    def _sign_envelope(self, envelope: Envelope) -> tuple[bytes, bytes]:
        """Internal primitive restricted to the Product-create command contract."""
        if (
            envelope.operation != "PRODUCT_CREATE"
            or envelope.actor_type != "USER"
            or envelope.target is None
            or envelope.target[0] != "CATEGORY"
            or envelope.payload_schema_version != 1
        ):
            raise ValueError("application signer is not a general-purpose command oracle")
        message = encode(envelope)
        signature = self._signing_key.sign(message).signature
        return message, signature

    def __repr__(self) -> str:
        return f"{type(self).__name__}(key_id={self.key_id!r}, private_seed=<redacted>)"
