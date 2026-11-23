import uuid

from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.test import TestCase

from catalog.models import Brand, CatalogAuditEvent, CatalogOutboxEvent, Category, CatalogScope, CatalogScopeType
from catalog.services.revisions import create_category_revision
from catalog.test_helpers import _fixture_governance_actors
from catalog.services.audit import record_catalog_event


class CatalogAuditOutboxTests(TestCase):
    def setUp(self):
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        self.category = Category.objects.create()
        self.scope = CatalogScope.objects.get(scope_type=CatalogScopeType.GLOBAL)
        self.event_id = uuid.uuid4()
        self.correlation_id = uuid.uuid4()

    def _record(self, **overrides):
        values = {
            "actor": self.editor,
            "action": "CATALOG_SCOPE_CREATED",
            "entity": self.scope,
            "event_type": "catalog.governance.scope_created.v1",
            "payload": {"scope_id": self.scope.pk, "scope_type": CatalogScopeType.GLOBAL},
            "before_state": {"published": False},
            "after_state": {"published": True},
            "reason": "test",
            "event_id": self.event_id,
            "correlation_id": self.correlation_id,
        }
        values.update(overrides)
        return record_catalog_event(**values)

    def test_audit_and_outbox_are_created_together(self):
        audit, outbox, audit_created, outbox_created = self._record()
        self.assertTrue(audit_created)
        self.assertTrue(outbox_created)
        self.assertEqual(audit.event_id, outbox.event_id)
        self.assertEqual(audit.entity_id, self.scope.pk)
        self.assertEqual(outbox.aggregate_id, self.scope.pk)
        self.assertEqual(outbox.status, CatalogOutboxEvent.Status.PENDING)
        self.assertEqual(outbox.payload["audit_event_id"], audit.pk)

    def test_scope_event_rejects_a_payload_to_another_scope(self):
        with self.assertRaises(ValidationError):
            self._record(payload={
                "scope_id": self.scope.pk + 1,
                "scope_type": CatalogScopeType.GLOBAL,
            })

    def test_repeated_event_id_is_idempotent(self):
        first = self._record()
        second = self._record()
        self.assertEqual(first[0].pk, second[0].pk)
        self.assertEqual(first[1].pk, second[1].pk)
        self.assertEqual(first[2:], (True, True))
        self.assertEqual(second[2:], (False, False))
        self.assertEqual(CatalogAuditEvent.objects.count(), 1)
        self.assertEqual(CatalogOutboxEvent.objects.count(), 1)

    def test_reusing_event_id_with_different_payload_is_rejected(self):
        self._record()
        with self.assertRaises(ValidationError):
            self._record(payload={"tampered": True})

    def test_audit_and_outbox_roll_back_with_domain_transaction(self):
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                self._record()
                raise RuntimeError("simulate publication failure")
        self.assertFalse(CatalogAuditEvent.objects.exists())
        self.assertFalse(CatalogOutboxEvent.objects.exists())

    def test_audit_is_immutable_in_model_and_database(self):
        audit, _, _, _ = self._record()
        with self.assertRaises(ValidationError):
            audit.save()
        with self.assertRaises(ValidationError):
            audit.delete()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_catalogauditevent SET action = %s WHERE id = %s",
                        ["FORGED", audit.pk],
                    )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM catalog_catalogauditevent WHERE id = %s",
                        [audit.pk],
                    )

    def test_outbox_identity_and_payload_are_immutable(self):
        _, outbox, _, _ = self._record()
        with self.assertRaises(ValidationError):
            outbox.save()
        with self.assertRaises(ValidationError):
            outbox.delete()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_catalogoutboxevent SET payload = %s WHERE id = %s",
                        ['{"forged": true}', outbox.pk],
                    )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM catalog_catalogoutboxevent WHERE id = %s",
                        [outbox.pk],
                    )

    def test_outbox_allows_delivery_state_update_but_not_after_terminal(self):
        _, outbox, _, _ = self._record()
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE catalog_catalogoutboxevent SET status = %s, attempt_count = %s WHERE id = %s",
                ["PROCESSING", 1, outbox.pk],
            )
        outbox.refresh_from_db()
        self.assertEqual(outbox.status, CatalogOutboxEvent.Status.PROCESSING)
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE catalog_catalogoutboxevent SET status = %s, delivered_at = NOW() WHERE id = %s",
                ["DELIVERED", outbox.pk],
            )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_catalogoutboxevent SET last_error = %s WHERE id = %s",
                        ["after delivery", outbox.pk],
                    )

    def test_revision_must_belong_to_the_supplied_identity(self):
        revision = create_category_revision(actor=self.editor, category_id=self.category.pk, name="دسته آزمایشی")
        other_identity = Brand.objects.create()
        with self.assertRaises(ValidationError):
            self._record(entity=other_identity, revision=revision)
