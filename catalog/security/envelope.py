"""Canonical v1 PinMarket signed-command envelope codec.

This module defines the stable bytes signed by the application signer and
verified by PostgreSQL. It performs wire validation only; authorization and
operation-specific payload validation belong to the verifier.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import struct
import uuid


MAGIC = b"PMCATSGN"
ENVELOPE_VERSION = 1
ALGORITHM_ED25519 = 1
MAX_KEY_ID_BYTES = 64
MAX_PAYLOAD_BYTES = 1_048_576
MAX_ENVELOPE_BYTES = 1_048_768
MAX_COMMAND_LIFETIME_US = 300_000_000  # Candidate maximum: five minutes.

OPERATIONS = {
    "AUDIT_OUTBOX_APPEND": 1,
    "ROLE_GRANT": 2,
    "ROLE_REVOKE": 3,
    "CATEGORY_SCOPE_CREATE": 4,
    "ENTITY_SCOPE_CREATE": 5,
    "CATEGORY_TRANSFER_APPLY": 6,
    "CATEGORY_TRANSFER_SUBMIT": 7,
    "CATEGORY_TRANSFER_DECIDE": 8,
    "PRODUCT_CREATE": 9,
}
ACTOR_TYPES = {"USER": 1, "SYSTEM": 2}
TARGET_TYPES = {
    "USER": 1,
    "CATEGORY": 2,
    "PRODUCT": 3,
    "PRODUCT_MODEL": 4,
    "PRODUCT_VARIANT": 5,
    "ATTRIBUTE_DEFINITION": 6,
    "ATTRIBUTE_CHOICE": 7,
    "BRAND": 8,
    "VARIANT_PACKAGE": 9,
    "PRODUCT_RELATIONSHIP": 10,
}
SCOPE_TYPES = {"GLOBAL": 1, "CATEGORY": 2, "ENTITY": 3}

_OPERATION_NAMES = {value: key for key, value in OPERATIONS.items()}
_ACTOR_NAMES = {value: key for key, value in ACTOR_TYPES.items()}
_TARGET_NAMES = {value: key for key, value in TARGET_TYPES.items()}
_SCOPE_NAMES = {value: key for key, value in SCOPE_TYPES.items()}
_KEY_ID_RE = re.compile(rb"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_U64_MAX = (1 << 63) - 1
_I64_MAX = (1 << 63) - 1


class EnvelopeError(ValueError):
    """Raised when an envelope is not valid under the v1 wire contract."""


@dataclass(frozen=True)
class Envelope:
    key_id: str
    operation: str
    issued_at_us: int
    expires_at_us: int
    command_id: uuid.UUID
    nonce: bytes
    actor_type: str
    actor_id: int
    target: tuple[str, int] | None
    scope_type: str
    scope_id: int
    payload_schema_version: int
    payload: bytes


def _bounded_positive_int(value: int, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= _U64_MAX:
        raise EnvelopeError(f"{label} must be an integer in [1, 2^63-1]")


def _uint(value: int, maximum: int, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= maximum:
        raise EnvelopeError(f"{label} is outside its unsigned integer range")


def _validate(envelope: Envelope) -> bytes:
    if not isinstance(envelope, Envelope):
        raise EnvelopeError("expected Envelope")
    if not isinstance(envelope.key_id, str):
        raise EnvelopeError("key_id must be text")
    try:
        key_id = envelope.key_id.encode("ascii")
    except UnicodeEncodeError as exc:
        raise EnvelopeError("key_id must be ASCII") from exc
    if not _KEY_ID_RE.fullmatch(key_id):
        raise EnvelopeError("key_id must match [A-Za-z0-9][A-Za-z0-9._-]{0,63}")

    if not isinstance(envelope.operation, str) or envelope.operation not in OPERATIONS:
        raise EnvelopeError("unknown operation code")
    if not isinstance(envelope.actor_type, str) or envelope.actor_type not in ACTOR_TYPES:
        raise EnvelopeError("unknown actor type")
    if not isinstance(envelope.scope_type, str) or envelope.scope_type not in SCOPE_TYPES:
        raise EnvelopeError("unknown scope type")
    _bounded_positive_int(envelope.actor_id, "actor_id")
    _bounded_positive_int(envelope.scope_id, "scope_id")

    if not isinstance(envelope.command_id, uuid.UUID) or envelope.command_id.int == 0:
        raise EnvelopeError("command_id must be a non-zero UUID")
    if not isinstance(envelope.nonce, bytes) or len(envelope.nonce) != 16 or not any(envelope.nonce):
        raise EnvelopeError("nonce must be 16 non-zero bytes")

    for value, label in ((envelope.issued_at_us, "issued_at_us"),
                         (envelope.expires_at_us, "expires_at_us")):
        _uint(value, _I64_MAX, label)
    if envelope.expires_at_us <= envelope.issued_at_us:
        raise EnvelopeError("expires_at_us must be later than issued_at_us")
    if envelope.expires_at_us - envelope.issued_at_us > MAX_COMMAND_LIFETIME_US:
        raise EnvelopeError("command lifetime exceeds the five-minute v1 limit")

    if envelope.target is not None:
        if not isinstance(envelope.target, tuple) or len(envelope.target) != 2:
            raise EnvelopeError("target must be None or a (type, id) tuple")
        target_type, target_id = envelope.target
        if not isinstance(target_type, str) or target_type not in TARGET_TYPES:
            raise EnvelopeError("unknown target type")
        _bounded_positive_int(target_id, "target_id")

    _uint(envelope.payload_schema_version, 65535, "payload_schema_version")
    if envelope.payload_schema_version == 0:
        raise EnvelopeError("payload_schema_version must be non-zero")
    if not isinstance(envelope.payload, bytes) or not 1 <= len(envelope.payload) <= MAX_PAYLOAD_BYTES:
        raise EnvelopeError("payload must contain 1..1048576 bytes")
    return key_id


def encode(envelope: Envelope) -> bytes:
    """Return the unique v1 byte representation for a validated typed envelope."""
    key_id = _validate(envelope)
    target_present = 0 if envelope.target is None else 1
    output = bytearray(struct.pack(
        "!8sHBH", MAGIC, ENVELOPE_VERSION, ALGORITHM_ED25519, len(key_id)
    ))
    output.extend(key_id)
    output.extend(struct.pack(
        "!Hqq16s16sBQB",
        OPERATIONS[envelope.operation],
        envelope.issued_at_us,
        envelope.expires_at_us,
        envelope.command_id.bytes,
        envelope.nonce,
        ACTOR_TYPES[envelope.actor_type],
        envelope.actor_id,
        target_present,
    ))
    if envelope.target is not None:
        target_type, target_id = envelope.target
        output.extend(struct.pack("!BQ", TARGET_TYPES[target_type], target_id))
    output.extend(struct.pack(
        "!BQHI",
        SCOPE_TYPES[envelope.scope_type],
        envelope.scope_id,
        envelope.payload_schema_version,
        len(envelope.payload),
    ))
    output.extend(envelope.payload)
    if len(output) > MAX_ENVELOPE_BYTES:
        raise EnvelopeError("envelope exceeds maximum size")
    return bytes(output)


class _Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.offset = 0

    def take(self, size: int) -> bytes:
        if size < 0 or self.offset + size > len(self.data):
            raise EnvelopeError("truncated envelope")
        result = self.data[self.offset:self.offset + size]
        self.offset += size
        return result

    def unpack(self, fmt: str):
        size = struct.calcsize(fmt)
        return struct.unpack(fmt, self.take(size))


def decode(data: bytes) -> Envelope:
    """Parse exactly one envelope; reject unknown, truncated, or trailing bytes."""
    if not isinstance(data, bytes):
        raise EnvelopeError("envelope must be bytes")
    if not 1 <= len(data) <= MAX_ENVELOPE_BYTES:
        raise EnvelopeError("envelope size is outside allowed bounds")
    reader = _Reader(data)
    magic, version, algorithm, key_id_len = reader.unpack("!8sHBH")
    if magic != MAGIC:
        raise EnvelopeError("invalid domain-separation prefix")
    if version != ENVELOPE_VERSION:
        raise EnvelopeError("unsupported envelope version")
    if algorithm != ALGORITHM_ED25519:
        raise EnvelopeError("unsupported signature algorithm")
    if not 1 <= key_id_len <= MAX_KEY_ID_BYTES:
        raise EnvelopeError("invalid key_id length")
    key_id_raw = reader.take(key_id_len)
    if not _KEY_ID_RE.fullmatch(key_id_raw):
        raise EnvelopeError("invalid key_id encoding")

    (operation_code, issued_at_us, expires_at_us, command_raw, nonce,
     actor_code, actor_id, target_present) = reader.unpack("!Hqq16s16sBQB")
    if operation_code not in _OPERATION_NAMES:
        raise EnvelopeError("unknown operation code")
    if actor_code not in _ACTOR_NAMES:
        raise EnvelopeError("unknown actor type")
    if target_present not in (0, 1):
        raise EnvelopeError("invalid target presence tag")
    target = None
    if target_present:
        target_code, target_id = reader.unpack("!BQ")
        if target_code not in _TARGET_NAMES:
            raise EnvelopeError("unknown target type")
        target = (_TARGET_NAMES[target_code], target_id)

    scope_code, scope_id, payload_schema_version, payload_len = reader.unpack("!BQHI")
    if scope_code not in _SCOPE_NAMES:
        raise EnvelopeError("unknown scope type")
    if not 1 <= payload_len <= MAX_PAYLOAD_BYTES:
        raise EnvelopeError("invalid payload length")
    payload = reader.take(payload_len)
    if reader.offset != len(data):
        raise EnvelopeError("trailing bytes are forbidden")

    try:
        envelope = Envelope(
            key_id=key_id_raw.decode("ascii"),
            operation=_OPERATION_NAMES[operation_code],
            issued_at_us=issued_at_us,
            expires_at_us=expires_at_us,
            command_id=uuid.UUID(bytes=command_raw),
            nonce=nonce,
            actor_type=_ACTOR_NAMES[actor_code],
            actor_id=actor_id,
            target=target,
            scope_type=_SCOPE_NAMES[scope_code],
            scope_id=scope_id,
            payload_schema_version=payload_schema_version,
            payload=payload,
        )
        _validate(envelope)
    except (UnicodeDecodeError, ValueError) as exc:
        if isinstance(exc, EnvelopeError):
            raise
        raise EnvelopeError("invalid envelope field") from exc
    return envelope
