"""Build the fixed signed Product-create command envelope."""
from __future__ import annotations

import secrets
import time
import uuid

from .envelope import Envelope, MAX_COMMAND_LIFETIME_US
from .product_payload import ProductCreatePayload, encode_product_create_payload
from .signing import Ed25519CommandSigner


_SCOPE_NAMES = {1: "GLOBAL", 2: "CATEGORY", 3: "ENTITY"}


def build_product_create_envelope(
    *,
    key_id: str,
    actor_id: int,
    category_id: int,
    authority_scope_type: int,
    authority_scope_id: int,
    issued_at_us: int | None = None,
    command_id: uuid.UUID | None = None,
    nonce: bytes | None = None,
    correlation_id: uuid.UUID | None = None,
) -> Envelope:
    try:
        scope_type = _SCOPE_NAMES[authority_scope_type]
    except (KeyError, TypeError) as exc:
        raise ValueError("unsupported Product-create authority Scope type") from exc

    issued_at_us = issued_at_us if issued_at_us is not None else time.time_ns() // 1_000
    if nonce is not None and (
        not isinstance(nonce, bytes) or len(nonce) != 16 or not any(nonce)
    ):
        raise ValueError("nonce must be exactly 16 non-zero bytes")
    command_nonce = nonce if nonce is not None else secrets.token_bytes(16)
    while not any(command_nonce):
        command_nonce = secrets.token_bytes(16)

    return Envelope(
        key_id=key_id,
        operation="PRODUCT_CREATE",
        issued_at_us=issued_at_us,
        expires_at_us=issued_at_us + MAX_COMMAND_LIFETIME_US,
        command_id=command_id or uuid.uuid4(),
        nonce=command_nonce,
        actor_type="USER",
        actor_id=actor_id,
        target=("CATEGORY", category_id),
        scope_type=scope_type,
        scope_id=authority_scope_id,
        payload_schema_version=1,
        payload=encode_product_create_payload(
            ProductCreatePayload(correlation_id=correlation_id or uuid.uuid4())
        ),
    )


def sign_product_create_command(
    *,
    signer: Ed25519CommandSigner,
    actor_id: int,
    category_id: int,
    authority_scope_type: int,
    authority_scope_id: int,
    issued_at_us: int | None = None,
    command_id: uuid.UUID | None = None,
    nonce: bytes | None = None,
    correlation_id: uuid.UUID | None = None,
) -> tuple[bytes, bytes]:
    """Sign only the fixed Product-create command after service authorization/locking."""
    envelope = build_product_create_envelope(
        key_id=signer.key_id,
        actor_id=actor_id,
        category_id=category_id,
        authority_scope_type=authority_scope_type,
        authority_scope_id=authority_scope_id,
        issued_at_us=issued_at_us,
        command_id=command_id,
        nonce=nonce,
        correlation_id=correlation_id,
    )
    return signer._sign_envelope(envelope)
