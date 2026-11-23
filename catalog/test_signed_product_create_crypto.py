from __future__ import annotations

import uuid

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings
from nacl.signing import VerifyKey

from catalog.security.envelope import decode
from catalog.security.product_create import sign_product_create_command
from catalog.security.product_payload import (
    ProductCreatePayload,
    ProductCreatePayloadError,
    decode_product_create_payload,
    encode_product_create_payload,
)
from catalog.security.signing import Ed25519CommandSigner


class ProductCreateCryptoTests(SimpleTestCase):
    def setUp(self):
        self.seed = bytes(range(32))
        self.signer = Ed25519CommandSigner(key_id="catalog-test-v1", seed=self.seed)

    def test_product_create_golden_payload_and_round_trip(self):
        correlation_id = uuid.UUID("11223344-5566-7788-99aa-bbccddeeff00")
        payload = encode_product_create_payload(ProductCreatePayload(correlation_id))
        self.assertEqual(payload.hex(), "112233445566778899aabbccddeeff00")
        self.assertEqual(decode_product_create_payload(payload), ProductCreatePayload(correlation_id))

    def test_product_create_rejects_zero_and_malformed_payload(self):
        with self.assertRaises(ProductCreatePayloadError):
            encode_product_create_payload(ProductCreatePayload(uuid.UUID(int=0)))
        for malformed in (b"", bytes(15), bytes(17), bytes(16)):
            with self.subTest(size=len(malformed)), self.assertRaises(ProductCreatePayloadError):
                decode_product_create_payload(malformed)

    def test_application_signer_emits_canonical_detached_signature(self):
        message, signature = sign_product_create_command(
            signer=self.signer,
            actor_id=201,
            category_id=10,
            authority_scope_type=3,
            authority_scope_id=40,
            issued_at_us=1_800_000_000_000_000,
            command_id=uuid.UUID("aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"),
            nonce=bytes.fromhex("00112233445566778899aabbccddeeff"),
            correlation_id=uuid.UUID("11223344-5566-7788-99aa-bbccddeeff00"),
        )
        envelope = decode(message)
        self.assertEqual(decode(message), envelope)
        self.assertEqual(len(signature), 64)
        VerifyKey(bytes(self.signer._signing_key.verify_key)).verify(message, signature)

    def test_signer_redacts_private_seed_in_repr(self):
        self.assertNotIn(self.seed.hex(), repr(self.signer))
        self.assertIn("redacted", repr(self.signer))

    @override_settings(CATALOG_SIGNING_KEY_ID=None, CATALOG_SIGNING_PRIVATE_KEY_HEX=None)
    def test_signer_fails_closed_when_secret_configuration_is_missing(self):
        with self.assertRaises(ImproperlyConfigured):
            Ed25519CommandSigner.from_settings()

    @override_settings(
        CATALOG_SIGNING_KEY_ID="catalog-test-v1",
        CATALOG_SIGNING_PRIVATE_KEY_HEX=bytes(range(32)).hex(),
    )
    def test_signer_loads_only_a_32_byte_seed_from_settings(self):
        signer = Ed25519CommandSigner.from_settings()
        self.assertEqual(signer.key_id, "catalog-test-v1")
        self.assertNotIn(bytes(range(32)).hex(), repr(signer))
