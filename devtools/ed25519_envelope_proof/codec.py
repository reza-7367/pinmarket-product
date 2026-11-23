"""Compatibility import for disposable PostgreSQL proof tooling.

The application codec is the single source of truth for canonical envelope
bytes. Keep the proof harness importing this module to prevent wire drift.
"""
from catalog.security.envelope import (
    ACTOR_TYPES,
    ALGORITHM_ED25519,
    ENVELOPE_VERSION,
    MAGIC,
    MAX_COMMAND_LIFETIME_US,
    MAX_ENVELOPE_BYTES,
    MAX_KEY_ID_BYTES,
    MAX_PAYLOAD_BYTES,
    OPERATIONS,
    SCOPE_TYPES,
    TARGET_TYPES,
    Envelope,
    EnvelopeError,
    decode,
    encode,
)

__all__ = [
    "ACTOR_TYPES",
    "ALGORITHM_ED25519",
    "ENVELOPE_VERSION",
    "MAGIC",
    "MAX_COMMAND_LIFETIME_US",
    "MAX_ENVELOPE_BYTES",
    "MAX_KEY_ID_BYTES",
    "MAX_PAYLOAD_BYTES",
    "OPERATIONS",
    "SCOPE_TYPES",
    "TARGET_TYPES",
    "Envelope",
    "EnvelopeError",
    "decode",
    "encode",
]
