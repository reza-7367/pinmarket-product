from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from catalog.services.event_registry import validate_event_contract


class CatalogEventRegistryTests(SimpleTestCase):
    def test_known_governance_event_accepts_exact_payload(self):
        validate_event_contract(
            action="CATALOG_ROLE_GRANTED",
            event_type="catalog.governance.role_granted.v1",
            entity_type="catalog.catalogscope",
            revision_type="",
            payload={
                "assignment_id": 1,
                "user_id": 2,
                "role": "CATALOG_EDITOR",
                "scope_id": 3,
                "grantor_user_id": 4,
                "grantor_role": "CATALOG_ADMIN",
                "authority_assignment_id": 5,
                "authority_scope_id": 6,
            },
        )


    def test_governance_events_explicitly_accept_no_revision(self):
        validate_event_contract(
            action="CATALOG_SCOPE_CREATED",
            event_type="catalog.governance.scope_created.v1",
            entity_type="catalog.catalogscope",
            revision_type="",
            payload={"scope_id": 1, "scope_type": "GLOBAL"},
        )

    def test_unknown_pair_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_event_contract(
                action="CATALOG_ROLE_GRANTED",
                event_type="catalog.governance.role_revoked.v1",
                entity_type="catalog.catalogscope",
                revision_type="",
                payload={},
            )

    def test_extra_or_missing_payload_keys_are_rejected(self):
        with self.assertRaises(ValueError):
            validate_event_contract(
                action="CATALOG_SCOPE_CREATED",
                event_type="catalog.governance.scope_created.v1",
                entity_type="catalog.catalogscope",
                revision_type="",
                payload={"scope_id": 1},
            )

    def test_wrong_payload_type_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_event_contract(
                action="PRODUCT_CATEGORY_TRANSFER_SUBMITTED",
                event_type="catalog.product_category_transfer.submitted.v1",
                entity_type="catalog.productcategorytransfer",
                revision_type="",
                payload={
                    "transfer_request_id": "1",
                    "product_id": 2,
                    "source_category_id": 3,
                    "target_category_id": 4,
                    "required_approvals": 2,
                },
            )

    def test_transfer_event_uses_exact_aggregate(self):
        with self.assertRaises(ValueError):
            validate_event_contract(
                action="PRODUCT_CATEGORY_TRANSFER_SUBMITTED",
                event_type="catalog.product_category_transfer.submitted.v1",
                entity_type="catalog.product",
                revision_type="",
                payload={
                    "transfer_request_id": 1,
                    "product_id": 2,
                    "source_category_id": 3,
                    "target_category_id": 4,
                    "required_approvals": 2,
                },
            )


    def test_identity_lifecycle_review_started_accepts_identity_without_revision(self):
        validate_event_contract(
            action="REVIEW_STARTED",
            event_type="catalog.review.started.v1",
            entity_type="catalog.product",
            revision_type="",
            payload={"review_request_id": 7},
        )

    def test_identity_lifecycle_review_rejection_accepts_identity_without_revision(self):
        validate_event_contract(
            action="REVIEW_REJECT",
            event_type="catalog.review.reject.v1",
            entity_type="catalog.product",
            revision_type="",
            payload={
                "review_request_id": 7,
                "decision_id": 8,
                "status": "REJECTED",
                "comment": "not eligible",
            },
        )


    def test_media_event_accepts_positive_integer_string_identifiers(self):
        validate_event_contract(
            action="CATALOG_MEDIA_USAGE_ADDED",
            event_type="catalog.media.usage_added.v1",
            entity_type="catalog.product",
            revision_type="catalog.productrevision",
            payload={
                "usage_id": 1,
                "asset_id": "42",
                "derivative_id": "43",
                "usage_role": "PRIMARY_IMAGE",
                "position": 1,
                "is_primary": True,
            },
        )


    def test_media_event_accepts_uuid_identifiers(self):
        import uuid
        validate_event_contract(
            action="CATALOG_MEDIA_USAGE_ADDED",
            event_type="catalog.media.usage_added.v1",
            entity_type="catalog.product",
            revision_type="catalog.productrevision",
            payload={
                "usage_id": 1,
                "asset_id": str(uuid.uuid4()),
                "derivative_id": str(uuid.uuid4()),
                "usage_role": "PRIMARY_IMAGE",
                "position": 1,
                "is_primary": True,
            },
        )

    def test_media_event_rejects_non_positive_or_non_ascii_identifier_strings(self):
        payload = {
            "usage_id": 1,
            "asset_id": "0",
            "derivative_id": "43",
            "usage_role": "PRIMARY_IMAGE",
            "position": 1,
            "is_primary": True,
        }
        with self.assertRaises(ValueError):
            validate_event_contract(
                action="CATALOG_MEDIA_USAGE_ADDED",
                event_type="catalog.media.usage_added.v1",
                entity_type="catalog.product",
                revision_type="catalog.productrevision",
                payload=payload,
            )


    def test_media_usage_removal_accepts_the_string_ids_emitted_by_service(self):
        validate_event_contract(
            action="CATALOG_MEDIA_USAGE_REMOVED",
            event_type="catalog.media.usage_removed.v1",
            entity_type="catalog.product",
            revision_type="catalog.productrevision",
            payload={"usage_id": 1, "asset_id": "42", "derivative_id": "43"},
        )
