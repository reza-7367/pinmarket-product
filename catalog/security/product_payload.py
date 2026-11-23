"""Closed operation-specific Product-create payload v1."""
from __future__ import annotations

from dataclasses import dataclass
import uuid


class ProductCreatePayloadError(ValueError):
    pass


@dataclass(frozen=True)
class ProductCreatePayload:
    correlation_id: uuid.UUID


def encode_product_create_payload(value: ProductCreatePayload) -> bytes:
    if not isinstance(value, ProductCreatePayload):
        raise ProductCreatePayloadError("expected ProductCreatePayload")
    if not isinstance(value.correlation_id, uuid.UUID) or value.correlation_id.int == 0:
        raise ProductCreatePayloadError("correlation_id must be a non-zero UUID")
    return value.correlation_id.bytes


def decode_product_create_payload(data: bytes) -> ProductCreatePayload:
    if not isinstance(data, bytes) or len(data) != 16:
        raise ProductCreatePayloadError("Product-create payload must contain exactly 16 bytes")
    correlation_id = uuid.UUID(bytes=data)
    if correlation_id.int == 0:
        raise ProductCreatePayloadError("zero Product-create correlation UUID is forbidden")
    return ProductCreatePayload(correlation_id=correlation_id)
