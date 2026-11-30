from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path

from django.test import SimpleTestCase
from nacl.signing import VerifyKey

from catalog.security.envelope import decode
from catalog.security.product_create import sign_product_create_command
from catalog.security.product_payload import (
    ProductCreatePayload,
    ProductCreatePayloadError,
    decode_product_create_payload,
    encode_product_create_payload,
)
from catalog.security.signing import Ed25519CommandSigner, SignerConfigurationError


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
        VerifyKey(self.signer.public_key).verify(message, signature)

    def test_signer_redacts_private_seed_in_repr(self):
        self.assertNotIn(self.seed.hex(), repr(self.signer))
        self.assertIn("redacted", repr(self.signer))

    def test_signer_loads_only_raw_seed_from_signer_owned_private_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "seed"
            path.write_bytes(self.seed)
            os.chmod(path, 0o600)
            signer = Ed25519CommandSigner.from_seed_file(key_id="catalog-test-v1", path=str(path))
            self.assertEqual(signer.public_key, self.signer.public_key)
            self.assertNotIn(self.seed.hex(), repr(signer))

    def test_signer_rejects_group_or_world_access(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "seed"
            path.write_bytes(self.seed)
            os.chmod(path, 0o640)
            with self.assertRaises(SignerConfigurationError):
                Ed25519CommandSigner.from_seed_file(key_id="catalog-test-v1", path=str(path))

    def test_signer_rejects_symlink_seed_path(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "seed"
            link = Path(directory) / "seed-link"
            target.write_bytes(self.seed)
            os.chmod(target, 0o600)
            link.symlink_to(target)
            with self.assertRaises(SignerConfigurationError):
                Ed25519CommandSigner.from_seed_file(key_id="catalog-test-v1", path=str(link))
