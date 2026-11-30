"""Django adapter for the signed Product-create PostgreSQL boundary (F1 Stage 5).

The Runtime database role may execute exactly one function, ``catalog_security.consume_signed_command``.
Everything security-relevant (signature, key, window, replay, authorization under the Global Lock Order,
Product + initial history + ledger + outcome) happens inside that function in one atomic statement.

The adapter therefore:
  * takes NO locks and calls NO other database function;
  * reads the actor's authority only as a hint for the Scope claim (re-evaluated by the database);
  * keeps ``command_id`` stable: the caller supplies it, and nonce and payload correlation id are derived
    from it, so a retry with the same ``command_id`` is a semantic replay (RP-2) and never a second Product;
  * never retries on its own.
"""
from __future__ import annotations

import hashlib
import uuid

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, PermissionDenied, ValidationError
from django.db import DatabaseError, connection

from catalog.models import Product
from catalog.security.envelope import encode
from catalog.security.product_create import build_product_create_envelope
from catalog.security.signer_client import request_signature


class SignedCommandRejected(DatabaseError):
    """The database refused the signed command (verification, conflict or scope claim). Not retried."""

    def __init__(self, sqlstate, message):
        super().__init__(message)
        self.sqlstate = sqlstate


def _derive(label: bytes, command_id: uuid.UUID) -> bytes:
    return hashlib.sha256(b"PMCMD1:" + label + b":" + command_id.bytes).digest()[:16]


def derived_nonce(command_id: uuid.UUID) -> bytes:
    value = _derive(b"nonce", command_id)
    return value if any(value) else b"\x01" + value[1:]


def derived_correlation_id(command_id: uuid.UUID) -> uuid.UUID:
    value = _derive(b"correlation", command_id)
    return uuid.UUID(bytes=value if any(value) else b"\x01" + value[1:])


def _sqlstate(exc):
    cause = getattr(exc, "__cause__", None)
    return getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)


def create_product_signed(*, category_id: int, actor, command_id: uuid.UUID | None = None) -> Product:
    """Create a Product through ``consume_signed_command`` in the caller's transaction.

    ``command_id`` is the idempotency identity. Pass the same value to retry a request whose outcome is
    unknown: the database returns the recorded Product (after re-authorizing the actor) instead of creating
    another. When omitted, a fresh identity is generated, i.e. the call is not retry-safe.
    """
    if not connection.in_atomic_block:
        raise RuntimeError("signed Product creation requires an outer transaction.atomic()")
    if (
        actor is None
        or not getattr(actor, "is_authenticated", False)
        or not getattr(actor, "is_active", False)
        or not getattr(actor, "pk", None)
    ):
        raise PermissionDenied("An authenticated active Actor is required")
    if command_id is None:
        raise ValidationError("command_id is required for signed Product creation")
    if not isinstance(command_id, uuid.UUID) or command_id.int == 0:
        raise ValidationError("command_id must be a non-zero UUID")

    from catalog.services.authorization import resolve_product_create_authority

    authority = resolve_product_create_authority(actor, category_id)
    if authority is None:
        raise PermissionDenied("Actor has no current Product-create authority for this Category")

    key_id = getattr(settings, "CATALOG_SIGNING_KEY_ID", None)
    if not key_id:
        raise ImproperlyConfigured("CATALOG_SIGNING_KEY_ID must identify the active signer key")
    envelope = build_product_create_envelope(
        key_id=key_id,
        actor_id=actor.pk,
        category_id=category_id,
        authority_scope_type=authority[0],
        authority_scope_id=authority[1],
        command_id=command_id,
        nonce=derived_nonce(command_id),
        correlation_id=derived_correlation_id(command_id),
    )
    message = encode(envelope)
    signature = request_signature(message)

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT result_entity_type, result_entity_id, result_history_id
                FROM catalog_security.consume_signed_command(%s, %s)
                """,
                [message, signature],
            )
            result = cursor.fetchone()
    except DatabaseError as exc:
        state = _sqlstate(exc)
        if state == "42501":
            raise PermissionDenied("Actor has no current Product-create authority for this Category") from exc
        if state in ("22000", "22023", "23505", "PM001", "23503", "25000"):
            raise SignedCommandRejected(state, "signed Product-create command was rejected") from exc
        raise

    if (
        not result
        or result[0] != "PRODUCT"
        or not isinstance(result[1], int)
        or result[1] <= 0
        or not isinstance(result[2], int)
        or result[2] <= 0
    ):
        raise DatabaseError("signed Product-create verifier returned an invalid typed outcome")

    return Product.objects.get(pk=result[1])
