import unittest
import uuid

from devtools.ed25519_envelope_proof.payloads import (
    CategoryTransferApplyPayload,
    decode_category_transfer_apply_payload,
    encode_category_transfer_apply_payload,
    CategoryTransferSubmitPayload,
    encode_category_transfer_submit_payload,
    decode_category_transfer_submit_payload,
    CategoryTransferDecisionPayload,
    encode_category_transfer_decision_payload,
    decode_category_transfer_decision_payload,
    PayloadError,
    ProductCreatePayload,
    encode_product_create_payload,
    decode_product_create_payload,
    RoleGrantPayload,
    RoleRevokePayload,
    decode_role_grant_payload,
    decode_role_revoke_payload,
    encode_role_grant_payload,
    encode_role_revoke_payload,
)


GRANT_GOLDEN_HEX = (
    "0200000000000000110000000000000004"
    "112233445566778899aabbccddeeff00"
    "000c4772616e7420656469746f72"
)
REVOKE_GOLDEN_HEX = (
    "000000000000001700000000000000110000000000000004"
    "00112233445566778899aabbccddeeff"
    "001152656d6f7665207374616c6520726f6c65"
)


class RolePayloadCodecTests(unittest.TestCase):
    def test_role_grant_golden_vector_and_round_trip(self):
        value = RoleGrantPayload(
            role="CATALOG_EDITOR",
            authority_assignment_id=17,
            authority_scope_id=4,
            correlation_id=uuid.UUID("11223344-5566-7788-99aa-bbccddeeff00"),
            reason="Grant editor",
        )
        wire = encode_role_grant_payload(value)
        self.assertEqual(wire.hex(), GRANT_GOLDEN_HEX)
        self.assertEqual(decode_role_grant_payload(wire), value)
        self.assertEqual(encode_role_grant_payload(decode_role_grant_payload(wire)), wire)

    def test_role_revoke_golden_vector_and_round_trip(self):
        value = RoleRevokePayload(
            assignment_id=23,
            authority_assignment_id=17,
            authority_scope_id=4,
            correlation_id=uuid.UUID("00112233-4455-6677-8899-aabbccddeeff"),
            reason="Remove stale role",
        )
        wire = encode_role_revoke_payload(value)
        self.assertEqual(wire.hex(), REVOKE_GOLDEN_HEX)
        self.assertEqual(decode_role_revoke_payload(wire), value)
        self.assertEqual(encode_role_revoke_payload(decode_role_revoke_payload(wire)), wire)

    def test_grant_rejects_unknown_role_and_invalid_ids(self):
        base = dict(
            authority_assignment_id=17,
            authority_scope_id=4,
            correlation_id=uuid.UUID("11223344-5566-7788-99aa-bbccddeeff00"),
            reason="Grant editor",
        )
        for changes in (
            {"role": "ROOT"},
            {"role": ""},
            {"role": []},
            {"role": None},
            {"authority_assignment_id": 0},
            {"authority_scope_id": 0},
        ):
            values = {"role": "CATALOG_EDITOR", **base, **changes}
            with self.subTest(changes=changes), self.assertRaises(PayloadError):
                encode_role_grant_payload(RoleGrantPayload(**values))

    def test_revoke_rejects_invalid_ids(self):
        base = dict(
            assignment_id=23,
            authority_assignment_id=17,
            authority_scope_id=4,
            correlation_id=uuid.UUID("00112233-4455-6677-8899-aabbccddeeff"),
            reason="Remove stale role",
        )
        for field in ("assignment_id", "authority_assignment_id", "authority_scope_id"):
            values = {**base, field: 0}
            with self.subTest(field=field), self.assertRaises(PayloadError):
                encode_role_revoke_payload(RoleRevokePayload(**values))

    def test_reason_is_bounded_trimmed_nfc_utf8(self):
        grant = RoleGrantPayload(
            role="CATALOG_EDITOR",
            authority_assignment_id=17,
            authority_scope_id=4,
            correlation_id=uuid.UUID("11223344-5566-7788-99aa-bbccddeeff00"),
            reason="  padded  ",
        )
        with self.assertRaises(PayloadError):
            encode_role_grant_payload(grant)
        with self.assertRaises(PayloadError):
            encode_role_grant_payload(
                RoleGrantPayload(**{**grant.__dict__, "reason": "e\u0301"})
            )
        with self.assertRaises(PayloadError):
            encode_role_grant_payload(
                RoleGrantPayload(**{**grant.__dict__, "reason": "x" * 513})
            )
        with self.assertRaises(PayloadError):
            encode_role_grant_payload(
                RoleGrantPayload(**{**grant.__dict__, "reason": "bad\x00reason"})
            )

    def test_decoders_reject_truncation_trailing_and_invalid_codes(self):
        grant = bytes.fromhex(GRANT_GOLDEN_HEX)
        revoke = bytes.fromhex(REVOKE_GOLDEN_HEX)
        for malformed in (grant[:-1], grant + b"\x00", b""):
            with self.subTest(kind="grant", size=len(malformed)), self.assertRaises(PayloadError):
                decode_role_grant_payload(malformed)
        for malformed in (revoke[:-1], revoke + b"\x00", b""):
            with self.subTest(kind="revoke", size=len(malformed)), self.assertRaises(PayloadError):
                decode_role_revoke_payload(malformed)

        bad_role = bytearray(grant)
        bad_role[0] = 255
        with self.assertRaises(PayloadError):
            decode_role_grant_payload(bytes(bad_role))

        bad_utf8_grant = grant[:-1] + b"\xff"
        with self.assertRaises(PayloadError):
            decode_role_grant_payload(bad_utf8_grant)

        bad_utf8_revoke = revoke[:-1] + b"\xff"
        with self.assertRaises(PayloadError):
            decode_role_revoke_payload(bad_utf8_revoke)


class CategoryTransferPayloadCodecTests(unittest.TestCase):
    def setUp(self):
        self.value = CategoryTransferApplyPayload(
            transfer_id=101, product_id=202, source_category_id=10, target_category_id=20,
            source_decision_id=301, target_decision_id=302,
            source_authority_assignment_id=401, target_authority_assignment_id=402,
            correlation_id=uuid.UUID("11223344-5566-7788-99aa-bbccddeeff00"),
            reason="Move product to target",
        )

    def test_category_transfer_golden_vector_and_round_trip(self):
        wire = encode_category_transfer_apply_payload(self.value)
        self.assertEqual(
            wire.hex(),
            "000000000000006500000000000000ca"
            "000000000000000a0000000000000014"
            "000000000000012d000000000000012e"
            "00000000000001910000000000000192"
            "112233445566778899aabbccddeeff00"
            "00164d6f76652070726f6475637420746f20746172676574",
        )
        self.assertEqual(decode_category_transfer_apply_payload(wire), self.value)
        self.assertEqual(encode_category_transfer_apply_payload(decode_category_transfer_apply_payload(wire)), wire)

    def test_category_transfer_rejects_invalid_ids_and_duplicate_values(self):
        for field in (
            "transfer_id", "product_id", "source_category_id", "target_category_id",
            "source_decision_id", "target_decision_id",
            "source_authority_assignment_id", "target_authority_assignment_id",
        ):
            with self.subTest(field=field), self.assertRaises(PayloadError):
                encode_category_transfer_apply_payload(
                    CategoryTransferApplyPayload(**{**self.value.__dict__, field: 0})
                )
        for changes in (
            {"target_category_id": 10},
            {"target_decision_id": 301},
            {"target_authority_assignment_id": 401},
        ):
            with self.subTest(changes=changes), self.assertRaises(PayloadError):
                encode_category_transfer_apply_payload(
                    CategoryTransferApplyPayload(**{**self.value.__dict__, **changes})
                )

    def test_category_transfer_rejects_malformed_bytes(self):
        wire = encode_category_transfer_apply_payload(self.value)
        for malformed in (wire[:-1], wire + b"\\x00", b""):
            with self.subTest(size=len(malformed)), self.assertRaises(PayloadError):
                decode_category_transfer_apply_payload(malformed)
        with self.assertRaises(PayloadError):
            decode_category_transfer_apply_payload(wire[:-1] + b"\\xff")
        bad_uuid = bytearray(wire)
        bad_uuid[64:80] = bytes(16)
        with self.assertRaises(PayloadError):
            decode_category_transfer_apply_payload(bytes(bad_uuid))


class CategoryTransferLifecyclePayloadCodecTests(unittest.TestCase):
    def setUp(self):
        self.correlation = uuid.UUID("11223344-5566-7788-99aa-bbccddeeff00")

    def test_submit_golden_vector_and_round_trip(self):
        value = CategoryTransferSubmitPayload(
            transfer_id=130, product_id=202, source_category_id=10, target_category_id=20,
            correlation_id=self.correlation, reason="Move product to target",
        )
        wire = encode_category_transfer_submit_payload(value)
        self.assertEqual(
            wire.hex(),
            "000000000000008200000000000000ca000000000000000a0000000000000014"
            "112233445566778899aabbccddeeff000016"
            "4d6f76652070726f6475637420746f20746172676574",
        )
        self.assertEqual(decode_category_transfer_submit_payload(wire), value)
        self.assertEqual(encode_category_transfer_submit_payload(decode_category_transfer_submit_payload(wire)), wire)

    def test_submit_rejects_duplicate_categories_and_noncanonical_reason(self):
        value = CategoryTransferSubmitPayload(130,202,10,10,self.correlation,"reason")
        with self.assertRaises(PayloadError):
            encode_category_transfer_submit_payload(value)
        for reason in (" reason", "reason ", "\u00a0reason", "re\u0301ason"):
            with self.subTest(reason=reason), self.assertRaises(PayloadError):
                encode_category_transfer_submit_payload(
                    CategoryTransferSubmitPayload(130,202,10,20,self.correlation,reason)
                )

    def test_decision_golden_vector_and_round_trip(self):
        value = CategoryTransferDecisionPayload(
            decision_id=401, transfer_id=130, product_id=202, source_category_id=10, target_category_id=20,
            side="SOURCE", decision="APPROVE", authority_assignment_id=7001,
            authority_scope_id=10, correlation_id=self.correlation,
            comment="approve source transfer",
        )
        wire = encode_category_transfer_decision_payload(value)
        self.assertEqual(
            wire.hex(),
            "0000000000000191000000000000008200000000000000ca"
            "000000000000000a0000000000000014"
            "01010000000000001b59000000000000000a"
            "112233445566778899aabbccddeeff000017"
            "617070726f766520736f75726365207472616e73666572",
        )
        self.assertEqual(decode_category_transfer_decision_payload(wire), value)
        self.assertEqual(encode_category_transfer_decision_payload(decode_category_transfer_decision_payload(wire)), wire)

    def test_decision_supports_empty_comment_and_rejects_invalid_fields(self):
        value = CategoryTransferDecisionPayload(
            decision_id=401, transfer_id=130, product_id=202, source_category_id=10, target_category_id=20,
            side="TARGET", decision="REJECT", authority_assignment_id=7002,
            authority_scope_id=20, correlation_id=self.correlation, comment="",
        )
        wire = encode_category_transfer_decision_payload(value)
        self.assertEqual(decode_category_transfer_decision_payload(wire), value)
        for changes in (
            {"side":"OTHER"}, {"decision":"MAYBE"},
            {"source_category_id":20}, {"authority_scope_id":0},
            {"comment":" comment"}, {"comment":"re\u0301ject"}, {"comment":"a\x00b"},
        ):
            with self.subTest(changes=changes), self.assertRaises(PayloadError):
                encode_category_transfer_decision_payload(
                    CategoryTransferDecisionPayload(**{**value.__dict__, **changes})
                )

    def test_submit_and_decision_decoders_reject_trailing_or_malformed_bytes(self):
        submit = encode_category_transfer_submit_payload(
            CategoryTransferSubmitPayload(130,202,10,20,self.correlation,"reason")
        )
        decision = encode_category_transfer_decision_payload(
            CategoryTransferDecisionPayload(401,130,202,10,20,"SOURCE","APPROVE",7001,10,self.correlation,"")
        )
        with self.assertRaises(PayloadError):
            decode_category_transfer_submit_payload(submit+b"\\x00")
        with self.assertRaises(PayloadError):
            decode_category_transfer_decision_payload(decision+b"\\x00")
        bad = bytearray(decision)
        bad[40] = 3
        with self.assertRaises(PayloadError):
            decode_category_transfer_decision_payload(bytes(bad))


if __name__ == "__main__":
    unittest.main()


class ProductCreatePayloadCodecTests(unittest.TestCase):
    def test_product_create_fixed_golden_vector_and_round_trip(self):
        value = ProductCreatePayload(
            correlation_id=uuid.UUID("11223344-5566-7788-99aa-bbccddeeff00")
        )
        wire = encode_product_create_payload(value)
        self.assertEqual(wire.hex(), "112233445566778899aabbccddeeff00")
        self.assertEqual(decode_product_create_payload(wire), value)
        self.assertEqual(encode_product_create_payload(decode_product_create_payload(wire)), wire)

    def test_product_create_rejects_zero_uuid_and_malformed_payloads(self):
        with self.assertRaises(PayloadError):
            encode_product_create_payload(ProductCreatePayload(uuid.UUID(int=0)))
        for malformed in (b"", bytes(15), bytes(17), bytes(16)):
            with self.subTest(size=len(malformed)), self.assertRaises(PayloadError):
                decode_product_create_payload(malformed)
