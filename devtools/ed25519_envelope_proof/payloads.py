"""Closed, version-1 binary payload schemas for Catalog role governance proof.

Payload bytes are signed as part of the outer envelope. These codecs are
disposable proof code, not yet the production Audit/Outbox JSON adapter.
"""
from __future__ import annotations

from dataclasses import dataclass
import struct
import unicodedata
import uuid

from catalog.security.product_payload import (
    ProductCreatePayload,
    ProductCreatePayloadError,
    decode_product_create_payload as _decode_product_create_payload,
    encode_product_create_payload as _encode_product_create_payload,
)


ROLE_CODES = {
    "CATALOG_ADMIN": 1,
    "CATALOG_EDITOR": 2,
    "CATALOG_REVIEWER": 3,
    "CATALOG_VIEWER": 4,
}
_ROLE_NAMES = {value: key for key, value in ROLE_CODES.items()}
MAX_REASON_BYTES = 512
_MAX_ID = (1 << 63) - 1


class PayloadError(ValueError):
    """Raised when an operation-specific payload is not canonical."""


@dataclass(frozen=True)
class RoleGrantPayload:
    role: str
    authority_assignment_id: int
    authority_scope_id: int
    correlation_id: uuid.UUID
    reason: str


@dataclass(frozen=True)
class RoleRevokePayload:
    assignment_id: int
    authority_assignment_id: int
    authority_scope_id: int
    correlation_id: uuid.UUID
    reason: str


def _positive_id(value: int, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= _MAX_ID:
        raise PayloadError(f"{label} must be a positive bigint")


def _reason_bytes(reason: str) -> bytes:
    if not isinstance(reason, str):
        raise PayloadError("reason must be text")
    if not reason or reason != reason.strip() or "\x00" in reason:
        raise PayloadError("reason must be non-empty, trimmed text without NUL")
    if unicodedata.normalize("NFC", reason) != reason:
        raise PayloadError("reason must use Unicode NFC normalization")
    try:
        encoded = reason.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise PayloadError("reason is not valid UTF-8 text") from exc
    if not 1 <= len(encoded) <= MAX_REASON_BYTES:
        raise PayloadError("reason must contain 1..512 UTF-8 bytes")
    return encoded


def _correlation_bytes(value: uuid.UUID) -> bytes:
    if not isinstance(value, uuid.UUID) or value.int == 0:
        raise PayloadError("correlation_id must be a non-zero UUID")
    return value.bytes


def encode_role_grant_payload(value: RoleGrantPayload) -> bytes:
    if not isinstance(value, RoleGrantPayload):
        raise PayloadError("expected RoleGrantPayload")
    if not isinstance(value.role, str) or value.role not in ROLE_CODES:
        raise PayloadError("unknown Catalog role")
    _positive_id(value.authority_assignment_id, "authority_assignment_id")
    _positive_id(value.authority_scope_id, "authority_scope_id")
    reason = _reason_bytes(value.reason)
    correlation = _correlation_bytes(value.correlation_id)
    return (
        struct.pack(
            "!BQQ16sH",
            ROLE_CODES[value.role],
            value.authority_assignment_id,
            value.authority_scope_id,
            correlation,
            len(reason),
        )
        + reason
    )


def decode_role_grant_payload(data: bytes) -> RoleGrantPayload:
    if not isinstance(data, bytes) or len(data) < struct.calcsize("!BQQ16sH") + 1:
        raise PayloadError("truncated role-grant payload")
    role_code, authority_assignment_id, authority_scope_id, correlation_raw, reason_len = (
        struct.unpack("!BQQ16sH", data[:35])
    )
    if role_code not in _ROLE_NAMES:
        raise PayloadError("unknown Catalog role code")
    if not 1 <= reason_len <= MAX_REASON_BYTES or len(data) != 35 + reason_len:
        raise PayloadError("invalid role-grant reason length or trailing bytes")
    try:
        reason = data[35:].decode("utf-8", errors="strict")
        correlation_id = uuid.UUID(bytes=correlation_raw)
    except (UnicodeDecodeError, ValueError) as exc:
        raise PayloadError("invalid role-grant text or UUID") from exc
    value = RoleGrantPayload(
        role=_ROLE_NAMES[role_code],
        authority_assignment_id=authority_assignment_id,
        authority_scope_id=authority_scope_id,
        correlation_id=correlation_id,
        reason=reason,
    )
    _positive_id(value.authority_assignment_id, "authority_assignment_id")
    _positive_id(value.authority_scope_id, "authority_scope_id")
    _correlation_bytes(value.correlation_id)
    _reason_bytes(value.reason)
    return value


def encode_role_revoke_payload(value: RoleRevokePayload) -> bytes:
    if not isinstance(value, RoleRevokePayload):
        raise PayloadError("expected RoleRevokePayload")
    _positive_id(value.assignment_id, "assignment_id")
    _positive_id(value.authority_assignment_id, "authority_assignment_id")
    _positive_id(value.authority_scope_id, "authority_scope_id")
    reason = _reason_bytes(value.reason)
    correlation = _correlation_bytes(value.correlation_id)
    return (
        struct.pack(
            "!QQQ16sH",
            value.assignment_id,
            value.authority_assignment_id,
            value.authority_scope_id,
            correlation,
            len(reason),
        )
        + reason
    )


def decode_role_revoke_payload(data: bytes) -> RoleRevokePayload:
    if not isinstance(data, bytes) or len(data) < struct.calcsize("!QQQ16sH") + 1:
        raise PayloadError("truncated role-revoke payload")
    assignment_id, authority_assignment_id, authority_scope_id, correlation_raw, reason_len = (
        struct.unpack("!QQQ16sH", data[:42])
    )
    if not 1 <= reason_len <= MAX_REASON_BYTES or len(data) != 42 + reason_len:
        raise PayloadError("invalid role-revoke reason length or trailing bytes")
    try:
        reason = data[42:].decode("utf-8", errors="strict")
        correlation_id = uuid.UUID(bytes=correlation_raw)
    except (UnicodeDecodeError, ValueError) as exc:
        raise PayloadError("invalid role-revoke text or UUID") from exc
    value = RoleRevokePayload(
        assignment_id=assignment_id,
        authority_assignment_id=authority_assignment_id,
        authority_scope_id=authority_scope_id,
        correlation_id=correlation_id,
        reason=reason,
    )
    _positive_id(value.assignment_id, "assignment_id")
    _positive_id(value.authority_assignment_id, "authority_assignment_id")
    _positive_id(value.authority_scope_id, "authority_scope_id")
    _correlation_bytes(value.correlation_id)
    _reason_bytes(value.reason)
    return value


@dataclass(frozen=True)
class CategoryTransferApplyPayload:
    transfer_id: int
    product_id: int
    source_category_id: int
    target_category_id: int
    source_decision_id: int
    target_decision_id: int
    source_authority_assignment_id: int
    target_authority_assignment_id: int
    correlation_id: uuid.UUID
    reason: str


def encode_category_transfer_apply_payload(value: CategoryTransferApplyPayload) -> bytes:
    if not isinstance(value, CategoryTransferApplyPayload):
        raise PayloadError("expected CategoryTransferApplyPayload")
    id_fields = (
        "transfer_id", "product_id", "source_category_id", "target_category_id",
        "source_decision_id", "target_decision_id",
        "source_authority_assignment_id", "target_authority_assignment_id",
    )
    for field in id_fields:
        _positive_id(getattr(value, field), field)
    if value.source_category_id == value.target_category_id:
        raise PayloadError("source and target Category must differ")
    if value.source_decision_id == value.target_decision_id:
        raise PayloadError("source and target decisions must differ")
    if value.source_authority_assignment_id == value.target_authority_assignment_id:
        raise PayloadError("source and target authority assignments must differ")
    reason = _reason_bytes(value.reason)
    correlation = _correlation_bytes(value.correlation_id)
    return struct.pack(
        "!QQQQQQQQ16sH",
        value.transfer_id, value.product_id,
        value.source_category_id, value.target_category_id,
        value.source_decision_id, value.target_decision_id,
        value.source_authority_assignment_id, value.target_authority_assignment_id,
        correlation, len(reason),
    ) + reason


def decode_category_transfer_apply_payload(data: bytes) -> CategoryTransferApplyPayload:
    header_size = struct.calcsize("!QQQQQQQQ16sH")
    if not isinstance(data, bytes) or len(data) < header_size + 1:
        raise PayloadError("truncated Category transfer payload")
    values = struct.unpack("!QQQQQQQQ16sH", data[:header_size])
    (transfer_id, product_id, source_category_id, target_category_id,
     source_decision_id, target_decision_id, source_authority_assignment_id,
     target_authority_assignment_id, correlation_raw, reason_len) = values
    if not 1 <= reason_len <= MAX_REASON_BYTES or len(data) != header_size + reason_len:
        raise PayloadError("invalid Category transfer reason length or trailing bytes")
    try:
        correlation_id = uuid.UUID(bytes=correlation_raw)
        reason = data[header_size:].decode("utf-8", errors="strict")
    except (UnicodeDecodeError, ValueError) as exc:
        raise PayloadError("invalid Category transfer text or UUID") from exc
    value = CategoryTransferApplyPayload(
        transfer_id=transfer_id, product_id=product_id,
        source_category_id=source_category_id, target_category_id=target_category_id,
        source_decision_id=source_decision_id, target_decision_id=target_decision_id,
        source_authority_assignment_id=source_authority_assignment_id,
        target_authority_assignment_id=target_authority_assignment_id,
        correlation_id=correlation_id, reason=reason,
    )
    if encode_category_transfer_apply_payload(value) != data:
        raise PayloadError("non-canonical Category transfer payload")
    return value


@dataclass(frozen=True)
class CategoryTransferSubmitPayload:
    transfer_id: int
    product_id: int
    source_category_id: int
    target_category_id: int
    correlation_id: uuid.UUID
    reason: str


@dataclass(frozen=True)
class CategoryTransferDecisionPayload:
    decision_id: int
    transfer_id: int
    product_id: int
    source_category_id: int
    target_category_id: int
    side: str
    decision: str
    authority_assignment_id: int
    authority_scope_id: int
    correlation_id: uuid.UUID
    comment: str = ""


def _comment_bytes(comment: str) -> bytes:
    if not isinstance(comment, str):
        raise PayloadError("comment must be text")
    if comment and (comment != comment.strip() or "\x00" in comment):
        raise PayloadError("comment must be empty or trimmed text without NUL")
    if unicodedata.normalize("NFC", comment) != comment:
        raise PayloadError("comment must use Unicode NFC normalization")
    try:
        encoded = comment.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise PayloadError("comment is not valid UTF-8 text") from exc
    if len(encoded) > MAX_REASON_BYTES:
        raise PayloadError("comment must contain at most 512 UTF-8 bytes")
    return encoded


def encode_category_transfer_submit_payload(value: CategoryTransferSubmitPayload) -> bytes:
    if not isinstance(value, CategoryTransferSubmitPayload):
        raise PayloadError("expected CategoryTransferSubmitPayload")
    _positive_id(value.transfer_id, "transfer_id")
    _positive_id(value.product_id, "product_id")
    _positive_id(value.source_category_id, "source_category_id")
    _positive_id(value.target_category_id, "target_category_id")
    if value.source_category_id == value.target_category_id:
        raise PayloadError("source and target Category must differ")
    reason = _reason_bytes(value.reason)
    correlation = _correlation_bytes(value.correlation_id)
    return struct.pack(
        "!QQQQ16sH",
        value.transfer_id, value.product_id, value.source_category_id, value.target_category_id,
        correlation, len(reason),
    ) + reason


def decode_category_transfer_submit_payload(data: bytes) -> CategoryTransferSubmitPayload:
    header_size = struct.calcsize("!QQQQ16sH")
    if not isinstance(data, bytes) or len(data) < header_size + 1:
        raise PayloadError("truncated Category transfer submit payload")
    transfer_id, product_id, source_id, target_id, correlation_raw, reason_len = struct.unpack(
        "!QQQQ16sH", data[:header_size]
    )
    if not 1 <= reason_len <= MAX_REASON_BYTES or len(data) != header_size + reason_len:
        raise PayloadError("invalid submit reason length or trailing bytes")
    try:
        correlation_id = uuid.UUID(bytes=correlation_raw)
        reason = data[header_size:].decode("utf-8", errors="strict")
    except (UnicodeDecodeError, ValueError) as exc:
        raise PayloadError("invalid submit reason or UUID") from exc
    value = CategoryTransferSubmitPayload(
        transfer_id, product_id, source_id, target_id, correlation_id, reason
    )
    if encode_category_transfer_submit_payload(value) != data:
        raise PayloadError("non-canonical Category transfer submit payload")
    return value


def encode_category_transfer_decision_payload(value: CategoryTransferDecisionPayload) -> bytes:
    if not isinstance(value, CategoryTransferDecisionPayload):
        raise PayloadError("expected CategoryTransferDecisionPayload")
    for field in (
        "decision_id", "transfer_id", "product_id", "source_category_id", "target_category_id",
        "authority_assignment_id", "authority_scope_id",
    ):
        _positive_id(getattr(value, field), field)
    if value.source_category_id == value.target_category_id:
        raise PayloadError("source and target Category must differ")
    side_codes = {"SOURCE": 1, "TARGET": 2}
    decision_codes = {"APPROVE": 1, "REJECT": 2}
    if value.side not in side_codes or value.decision not in decision_codes:
        raise PayloadError("unknown Category transfer side or decision")
    comment = _comment_bytes(value.comment)
    correlation = _correlation_bytes(value.correlation_id)
    return struct.pack(
        "!QQQQQBBQQ16sH",
        value.decision_id, value.transfer_id, value.product_id, value.source_category_id, value.target_category_id,
        side_codes[value.side], decision_codes[value.decision],
        value.authority_assignment_id, value.authority_scope_id,
        correlation, len(comment),
    ) + comment


def decode_category_transfer_decision_payload(data: bytes) -> CategoryTransferDecisionPayload:
    header_size = struct.calcsize("!QQQQQBBQQ16sH")
    if not isinstance(data, bytes) or len(data) < header_size:
        raise PayloadError("truncated Category transfer decision payload")
    values = struct.unpack("!QQQQQBBQQ16sH", data[:header_size])
    (decision_id, transfer_id, product_id, source_id, target_id, side_code, decision_code,
     authority_assignment_id, authority_scope_id, correlation_raw, comment_len) = values
    if side_code not in (1, 2) or decision_code not in (1, 2):
        raise PayloadError("unknown Category transfer side or decision code")
    if not 0 <= comment_len <= MAX_REASON_BYTES or len(data) != header_size + comment_len:
        raise PayloadError("invalid decision comment length or trailing bytes")
    try:
        correlation_id = uuid.UUID(bytes=correlation_raw)
        comment = data[header_size:].decode("utf-8", errors="strict")
    except (UnicodeDecodeError, ValueError) as exc:
        raise PayloadError("invalid decision comment or UUID") from exc
    value = CategoryTransferDecisionPayload(
        decision_id=decision_id, transfer_id=transfer_id, product_id=product_id,
        source_category_id=source_id, target_category_id=target_id,
        side="SOURCE" if side_code == 1 else "TARGET",
        decision="APPROVE" if decision_code == 1 else "REJECT",
        authority_assignment_id=authority_assignment_id,
        authority_scope_id=authority_scope_id,
        correlation_id=correlation_id, comment=comment,
    )
    if encode_category_transfer_decision_payload(value) != data:
        raise PayloadError("non-canonical Category transfer decision payload")
    return value


def encode_product_create_payload(value: ProductCreatePayload) -> bytes:
    try:
        return _encode_product_create_payload(value)
    except ProductCreatePayloadError as exc:
        raise PayloadError(str(exc)) from exc


def decode_product_create_payload(data: bytes) -> ProductCreatePayload:
    try:
        return _decode_product_create_payload(data)
    except ProductCreatePayloadError as exc:
        raise PayloadError(str(exc)) from exc
