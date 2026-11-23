"""Django adapter for the signed Product-create PostgreSQL boundary."""
from __future__ import annotations

import secrets
import uuid

from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, connection

from catalog.models import Product
from catalog.security.product_create import sign_product_create_command
from catalog.security.signing import Ed25519CommandSigner


def create_product_signed(*, category_id: int, actor) -> Product:
    """Create a Product through the fixed verifier API in the caller's transaction.

    The caller must already be inside transaction.atomic(). The preflight
    coordinator acquires the command and nonce advisory locks before Category
    -> Actor -> first qualifying Assignment locks. The signed consume function
    acquires the same pair before replay reservation and repeats authorization,
    preventing lock-order inversion for captured or nonce-colliding commands.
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

    # Generate the idempotency identity before locking so both the preflight
    # coordinator and consume API acquire the same advisory lock first.
    command_id = uuid.uuid4()
    nonce = secrets.token_bytes(16)
    while not any(nonce):
        nonce = secrets.token_bytes(16)

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT authority_scope_type, authority_scope_id
            FROM catalog_security.lock_product_create_authority(%s, %s, %s, %s)
            """,
            [actor.pk, category_id, command_id, nonce],
        )
        authority = cursor.fetchone()

    if not authority or authority[0] is None or authority[1] is None:
        raise PermissionDenied("Actor has no current Product-create authority for this Category")

    signer = Ed25519CommandSigner.from_settings()
    envelope, signature = sign_product_create_command(
        signer=signer,
        actor_id=actor.pk,
        category_id=category_id,
        authority_scope_type=int(authority[0]),
        authority_scope_id=authority[1],
        command_id=command_id,
        nonce=nonce,
    )

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT result_entity_type, result_entity_id, result_history_id
            FROM catalog_security.consume_signed_command(%s, %s)
            """,
            [envelope, signature],
        )
        result = cursor.fetchone()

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
