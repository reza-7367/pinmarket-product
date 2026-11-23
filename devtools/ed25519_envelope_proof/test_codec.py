import unittest
import uuid

from nacl.exceptions import BadSignatureError
from nacl.signing import SigningKey

from devtools.ed25519_envelope_proof.codec import (
    Envelope,
    EnvelopeError,
    TARGET_TYPES,
    OPERATIONS,
    decode,
    encode,
)


GOLDEN_HEX = (
    "504d43415453474e000101000b746573742d6b65792d3031"
    "00010006651728988000000665172c2c070000112233445566778899aabbccddeeff"
    "ffeeddccbbaa9988776655443322110001000000000000002a01"
    "0200000000000000630200000000000000070001000000050100020003"
)


def sample_envelope(**overrides):
    values = {
        "key_id": "test-key-01",
        "operation": "AUDIT_OUTBOX_APPEND",
        "issued_at_us": 1_800_000_000_000_000,
        "expires_at_us": 1_800_000_060_000_000,
        "command_id": uuid.UUID("00112233-4455-6677-8899-aabbccddeeff"),
        "nonce": bytes.fromhex("ffeeddccbbaa99887766554433221100"),
        "actor_type": "USER",
        "actor_id": 42,
        "target": ("CATEGORY", 99),
        "scope_type": "CATEGORY",
        "scope_id": 7,
        "payload_schema_version": 1,
        "payload": bytes.fromhex("0100020003"),
    }
    values.update(overrides)
    return Envelope(**values)


class CanonicalEnvelopeTests(unittest.TestCase):
    def test_fixed_golden_vector(self):
        self.assertEqual(encode(sample_envelope()).hex(), GOLDEN_HEX)
        self.assertEqual(len(bytes.fromhex(GOLDEN_HEX)), 113)

    def test_product_create_operation_code_is_frozen_at_nine(self):
        self.assertEqual(OPERATIONS["PRODUCT_CREATE"], 9)
        original = sample_envelope(operation="PRODUCT_CREATE", target=("CATEGORY", 99))
        self.assertEqual(decode(encode(original)), original)

    def test_decode_encode_round_trip(self):
        original = sample_envelope()
        wire = encode(original)
        self.assertEqual(decode(wire), original)
        self.assertEqual(encode(decode(wire)), wire)

    def test_absent_target_has_one_canonical_encoding(self):
        original = sample_envelope(target=None)
        wire = encode(original)
        self.assertIsNone(decode(wire).target)
        self.assertEqual(encode(decode(wire)), wire)

    def test_complete_catalog_entity_target_registry_round_trips(self):
        expected = {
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
        self.assertEqual(TARGET_TYPES, expected)
        for target_type, code in expected.items():
            with self.subTest(target_type=target_type):
                original = sample_envelope(target=(target_type, 123))
                wire = encode(original)
                decoded = decode(wire)
                self.assertEqual(decoded.target, (target_type, 123))
                target_code_offset = (
                    8 + 2 + 1 + 2 + len(b"test-key-01")
                    + 2 + 8 + 8 + 16 + 16 + 1 + 8 + 1
                )
                self.assertEqual(wire[target_code_offset], code)

    def test_external_ed25519_signature_covers_exact_envelope_bytes(self):
        signing_key = SigningKey(bytes(range(32)))
        wire = encode(sample_envelope())
        signature = signing_key.sign(wire).signature
        self.assertEqual(signing_key.verify_key.verify(wire, signature), wire)
        for index in range(len(wire)):
            changed = bytearray(wire)
            changed[index] ^= 1
            with self.subTest(byte_offset=index):
                with self.assertRaises(BadSignatureError):
                    signing_key.verify_key.verify(bytes(changed), signature)

    def test_utf8_payload_bytes_are_preserved_without_reserialization(self):
        payload = "کالای آزمایشی".encode("utf-8")
        decoded = decode(encode(sample_envelope(payload=payload)))
        self.assertEqual(decoded.payload, payload)

    def test_rejects_truncation_and_trailing_data(self):
        wire = encode(sample_envelope())
        for shortened in (wire[:-1], wire[:20], b""):
            with self.subTest(size=len(shortened)):
                with self.assertRaises(EnvelopeError):
                    decode(shortened)
        with self.assertRaisesRegex(EnvelopeError, "trailing"):
            decode(wire + b"\x00")

    def test_rejects_bad_header_and_unknown_codes(self):
        wire = bytearray(encode(sample_envelope()))
        mutations = []
        bad_magic = bytearray(wire)
        bad_magic[0] ^= 1
        mutations.append(bad_magic)
        bad_version = bytearray(wire)
        bad_version[8:10] = b"\x00\x02"
        mutations.append(bad_version)
        bad_algorithm = bytearray(wire)
        bad_algorithm[10] = 2
        mutations.append(bad_algorithm)
        # The operation code follows the 8-byte magic, version, algorithm,
        # key-id length, key-id bytes.
        bad_operation = bytearray(wire)
        operation_offset = 8 + 2 + 1 + 2 + len(b"test-key-01")
        bad_operation[operation_offset:operation_offset + 2] = b"\xff\xff"
        mutations.append(bad_operation)
        for malformed in mutations:
            with self.subTest(hex=malformed.hex()):
                with self.assertRaises(EnvelopeError):
                    decode(bytes(malformed))

    def test_rejects_noncanonical_presence_and_payload_lengths(self):
        wire = bytearray(encode(sample_envelope()))
        # Presence byte follows fixed command/actor fields.
        presence_offset = 8 + 2 + 1 + 2 + len(b"test-key-01") + 2 + 8 + 8 + 16 + 16 + 1 + 8
        bad_presence = bytearray(wire)
        bad_presence[presence_offset] = 2
        with self.assertRaisesRegex(EnvelopeError, "presence"):
            decode(bytes(bad_presence))

        # Payload length is the final four-byte integer before payload.
        payload_len_offset = len(wire) - len(sample_envelope().payload) - 4
        bad_payload_len = bytearray(wire)
        bad_payload_len[payload_len_offset:payload_len_offset + 4] = b"\x00\x10\x00\x00"
        with self.assertRaises(EnvelopeError):
            decode(bytes(bad_payload_len))

    def test_rejects_invalid_typed_values(self):
        invalid = [
            {"key_id": "clé"},
            {"key_id": "bad key"},
            {"operation": "UNREGISTERED"},
            {"operation": "GLOBAL_SCOPE_BOOTSTRAP"},
            {"actor_type": "ROOT"},
            {"actor_id": 0},
            {"target": ("UNREGISTERED", 1)},
            {"target": ("USER", 0)},
            {"scope_type": "UNKNOWN"},
            {"scope_id": 0},
            {"issued_at_us": -1},
            {"expires_at_us": 1_800_000_000_000_000},
            {"expires_at_us": 1_800_000_301_000_000},
            {"nonce": b"\x00" * 16},
            {"payload_schema_version": 0},
            {"payload": b""},
        ]
        for changes in invalid:
            with self.subTest(changes=changes):
                with self.assertRaises(EnvelopeError):
                    encode(sample_envelope(**changes))

    def test_rejects_zero_command_uuid(self):
        with self.assertRaises(EnvelopeError):
            encode(sample_envelope(command_id=uuid.UUID(int=0)))


if __name__ == "__main__":
    unittest.main()
