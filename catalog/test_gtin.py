from unittest.mock import patch
from decimal import Decimal

from catalog.test_helpers import publish_revision_for_test, publish_revisions_for_test, _fixture_governance_actors, ensure_test_sale_unit

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase
from queue import Queue
from threading import Barrier, Event, Lock, Thread, current_thread
import time
from django.utils import timezone

from catalog.models import Category, CategoryRevision, GTINAssignment, GTINChangeEvent, GTINChangeRequest, GTINCurrentAssignment, GTINIdentifier, Product, ProductRevision, ProductVariant, ProductVariantRevision
from catalog.services import (
    approve_gtin_change_request, normalize_gtin, reject_gtin_change_request,
    cancel_gtin_change_request, request_gtin_assignment, request_gtin_correction, request_gtin_reassignment, request_gtin_revocation,
    create_package_type, create_variant_package, create_variant_package_revision,
)
from measurement.models import SaleUnit


class GTINWorkflowTests(TestCase):
    def setUp(self):
        self.requester, self.reviewer, self.publisher = _fixture_governance_actors()
        self.editor = self.requester
        category = Category.objects.create()
        category_revision = CategoryRevision.objects.create(category=category, revision_number=1, name="عمومی")
        publish_revision_for_test(category_revision)
        product = Product.objects.create(category=category)
        product_revision = ProductRevision.objects.create(product=product, category_revision=category_revision, revision_number=1, name="محصول")
        unit = SaleUnit.objects.get(measurement_unit__code="ea")
        self.variant = ProductVariant.objects.create(product=product, sale_unit=unit)
        variant_revision = ProductVariantRevision.objects.create(product_variant=self.variant, product_revision=product_revision, sale_unit=unit, revision_number=1, minimum_quantity=Decimal("1"), sale_increment=Decimal("1"))
        publish_revisions_for_test([product_revision, variant_revision])
        package_type = create_package_type(code="gtin-unit", name="واحد", actor=self.editor)
        package = create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)
        self.package_revision = create_variant_package_revision(variant_package_id=package.pk, product_variant_revision_id=variant_revision.pk, package_type_id=package_type.pk, name="واحد", packaging_level="CONSUMER_UNIT", quantity="1", actor=self.editor)
        publish_revision_for_test(self.package_revision)

    def test_normalization_and_check_digit(self):
        self.assertEqual(normalize_gtin("۰۱۲۳۴۵۶۷۸۹۰۵"), "00012345678905")
        self.assertEqual(normalize_gtin("00012345678905"), "00012345678905")
        for value in ("12345671", "123", "00012345678904", "123456789012345"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                normalize_gtin(value)

    def test_inactive_user_cannot_submit_gtin_change_request(self):
        self.requester.is_active = False
        self.requester.save(update_fields=("is_active",))
        with self.assertRaises(ValidationError):
            request_gtin_assignment(
                gtin="00012345678905",
                target_revision_id=self.package_revision.pk,
                requested_by=self.requester,
                reason="درخواست از حساب غیرفعال",
            )
        self.assertFalse(GTINChangeRequest.objects.exists())
        self.assertFalse(GTINIdentifier.objects.exists())

    def test_initial_assignment_requires_independent_approval(self):
        req = request_gtin_assignment(gtin="00012345678905", target_revision_id=self.package_revision.pk, requested_by=self.requester, reason="ثبت شناسه")
        self.assertFalse(GTINCurrentAssignment.objects.exists())
        with self.assertRaises(ValidationError):
            approve_gtin_change_request(request_id=req.pk, reviewed_by=self.requester)
        approve_gtin_change_request(request_id=req.pk, reviewed_by=self.reviewer)
        current = GTINCurrentAssignment.objects.get()
        self.assertEqual(current.package_revision_id, self.package_revision.pk)
        self.assertEqual(current.identifier.gtin14, "00012345678905")
        self.assertEqual(GTINAssignment.objects.count(), 1)
        self.assertEqual(req.events.count(), 2)

    def test_pending_requests_prevent_duplicate_claims(self):
        request_gtin_assignment(gtin="00012345678905", target_revision_id=self.package_revision.pk, requested_by=self.requester, reason="اول")
        with self.assertRaises(ValidationError):
            request_gtin_assignment(gtin="00012345678905", target_revision_id=self.package_revision.pk, requested_by=self.requester, reason="تکراری")

    def test_gtin_revocation_locks_permission_before_current_assignment(self):
        initial = request_gtin_assignment(
            gtin="00012345678905",
            target_revision_id=self.package_revision.pk,
            requested_by=self.requester,
            reason="initial",
        )
        approve_gtin_change_request(request_id=initial.pk, reviewed_by=self.reviewer)
        assignment = GTINAssignment.objects.get()
        events = []
        from catalog.services import gtin as gtin_service
        original_permission = gtin_service.require_catalog_permission
        original_context_lock = gtin_service._lock_package_revision_context
        original_current_lock = GTINCurrentAssignment.objects.select_for_update

        def observe_permission(*args, **kwargs):
            events.append(("permission", kwargs.get("lock", True)))
            return original_permission(*args, **kwargs)

        def observe_context_lock(*args, **kwargs):
            events.append(("revision_identity", None))
            return original_context_lock(*args, **kwargs)

        def observe_current_lock(*args, **kwargs):
            events.append(("current_assignment", None))
            return original_current_lock(*args, **kwargs)

        with (
            patch("catalog.services.gtin.require_catalog_permission", side_effect=observe_permission),
            patch("catalog.services.gtin._lock_package_revision_context", side_effect=observe_context_lock),
            patch.object(GTINCurrentAssignment.objects, "select_for_update", side_effect=observe_current_lock),
        ):
            request_gtin_revocation(
                assignment_id=assignment.pk,
                requested_by=self.requester,
                reason="revoke",
            )

        self.assertEqual(
            events,
            [
                ("permission", False),
                ("revision_identity", None),
                ("permission", True),
                ("current_assignment", None),
            ],
        )

    def test_gtin_approval_locks_permission_before_current_assignment(self):
        initial = request_gtin_assignment(
            gtin="00012345678905",
            target_revision_id=self.package_revision.pk,
            requested_by=self.requester,
            reason="initial",
        )
        events = []
        from catalog.services import gtin as gtin_service
        original_permissions = gtin_service.require_catalog_permissions
        original_context_lock = gtin_service._lock_package_revision_context
        original_current_lock = GTINCurrentAssignment.objects.select_for_update

        def observe_permissions(actor, checks):
            checks = tuple(checks)
            events.append(("permission_batch", tuple(code for code, _ in checks)))
            return original_permissions(actor, checks)

        def observe_context_lock(*args, **kwargs):
            events.append("revision_identity")
            return original_context_lock(*args, **kwargs)

        def observe_current_lock(*args, **kwargs):
            events.append("current_assignment")
            return original_current_lock(*args, **kwargs)

        with (
            patch("catalog.services.gtin.require_catalog_permissions", side_effect=observe_permissions),
            patch("catalog.services.gtin._lock_package_revision_context", side_effect=observe_context_lock),
            patch.object(GTINCurrentAssignment.objects, "select_for_update", side_effect=observe_current_lock),
        ):
            approve_gtin_change_request(request_id=initial.pk, reviewed_by=self.reviewer)

        self.assertEqual(
            events,
            ["revision_identity", ("permission_batch", ("catalog.review", "catalog.approve")), "current_assignment"],
        )

    def test_revoke_preserves_assignment_history(self):
        req = request_gtin_assignment(gtin="00012345678905", target_revision_id=self.package_revision.pk, requested_by=self.requester, reason="اول")
        approve_gtin_change_request(request_id=req.pk, reviewed_by=self.reviewer)
        assignment = GTINAssignment.objects.get()
        revoke = request_gtin_revocation(assignment_id=assignment.pk, requested_by=self.requester, reason="ابطال")
        approve_gtin_change_request(request_id=revoke.pk, reviewed_by=self.reviewer)
        self.assertFalse(GTINCurrentAssignment.objects.exists())
        self.assertEqual(GTINAssignment.objects.count(), 1)
        self.assertEqual(revoke.events.count(), 2)

    def test_reassignment_moves_identifier_without_rewriting_old_assignment(self):
        req = request_gtin_assignment(gtin="00012345678905", target_revision_id=self.package_revision.pk, requested_by=self.requester, reason="اول")
        approve_gtin_change_request(request_id=req.pk, reviewed_by=self.reviewer)
        old = GTINAssignment.objects.get()
        package = create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)
        revision = create_variant_package_revision(variant_package_id=package.pk, product_variant_revision_id=self.package_revision.product_variant_revision_id, package_type_id=self.package_revision.package_type_id, name="بسته دوم", packaging_level="CASE", quantity="2", actor=self.editor)
        publish_revision_for_test(revision)
        transfer = request_gtin_reassignment(assignment_id=old.pk, target_revision_id=revision.pk, requested_by=self.requester, reason="انتقال")
        approve_gtin_change_request(request_id=transfer.pk, reviewed_by=self.reviewer)
        self.assertEqual(GTINAssignment.objects.count(), 2)
        self.assertEqual(GTINCurrentAssignment.objects.get().package_revision_id, revision.pk)
        self.assertEqual(GTINAssignment.objects.get(pk=old.pk).package_revision_id, self.package_revision.pk)

    def test_correction_replaces_gtin_for_same_revision(self):
        req = request_gtin_assignment(gtin="00012345678905", target_revision_id=self.package_revision.pk, requested_by=self.requester, reason="اول")
        approve_gtin_change_request(request_id=req.pk, reviewed_by=self.reviewer)
        old = GTINAssignment.objects.get()
        correction = request_gtin_correction(assignment_id=old.pk, new_gtin="00012345678912", requested_by=self.requester, reason="اصلاح")
        approve_gtin_change_request(request_id=correction.pk, reviewed_by=self.reviewer)
        self.assertEqual(GTINCurrentAssignment.objects.get().identifier.gtin14, "00012345678912")
        self.assertEqual(GTINAssignment.objects.count(), 2)

    def test_rejection_leaves_no_current_assignment(self):
        req = request_gtin_assignment(gtin="00012345678905", target_revision_id=self.package_revision.pk, requested_by=self.requester, reason="بررسی")
        reject_gtin_change_request(request_id=req.pk, reviewed_by=self.reviewer, review_note="رد")
        req.refresh_from_db()
        self.assertEqual(req.status, "REJECTED")
        self.assertFalse(GTINCurrentAssignment.objects.exists())
        self.assertEqual(GTINChangeEvent.objects.filter(request=req).count(), 2)

    def test_assignment_history_is_immutable_in_python_and_database(self):
        req = request_gtin_assignment(gtin="00012345678905", target_revision_id=self.package_revision.pk, requested_by=self.requester, reason="اول")
        approve_gtin_change_request(request_id=req.pk, reviewed_by=self.reviewer)
        assignment = GTINAssignment.objects.get()
        with self.assertRaises(ValidationError):
            assignment.save()
        with self.assertRaises(DatabaseError), transaction.atomic():
            GTINAssignment.objects.filter(pk=assignment.pk).update(identifier_id=9999)

    def test_draft_package_revision_cannot_receive_gtin(self):
        package = create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)
        draft = create_variant_package_revision(variant_package_id=package.pk, product_variant_revision_id=self.package_revision.product_variant_revision_id, package_type_id=self.package_revision.package_type_id, name="پیش‌نویس", packaging_level="CASE", quantity="2", actor=self.editor)
        with self.assertRaises(ValidationError):
            request_gtin_assignment(gtin="00012345678905", target_revision_id=draft.pk, requested_by=self.requester, reason="نامعتبر")



class GTINDatabaseHardeningTests(GTINWorkflowTests):
    def _postgres_only(self):
        if connection.vendor != "postgresql":
            self.skipTest("GTIN trigger guarantees are PostgreSQL-specific")

    def test_database_rejects_preapproved_request_insert(self):
        self._postgres_only()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                identifier = GTINIdentifier.objects.create(gtin14="00012345678905")
                GTINChangeRequest.objects.create(
                    action="ASSIGN", status="APPROVED",
                    identifier=identifier, target_revision=self.package_revision,
                    requested_by=self.requester, reviewed_by=self.reviewer,
                    reason="forged approval", reviewed_at=timezone.now(),
                )

    def test_database_rejects_current_pointer_delete_without_approved_change(self):
        self._postgres_only()
        request = request_gtin_assignment(
            gtin="00012345678905", target_revision_id=self.package_revision.pk,
            requested_by=self.requester, reason="initial",
        )
        approve_gtin_change_request(request_id=request.pk, reviewed_by=self.reviewer)
        current = GTINCurrentAssignment.objects.get()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                current.delete()

    def test_database_rejects_wrong_supersedes_chain(self):
        self._postgres_only()
        initial = request_gtin_assignment(
            gtin="00012345678905", target_revision_id=self.package_revision.pk,
            requested_by=self.requester, reason="initial",
        )
        approve_gtin_change_request(request_id=initial.pk, reviewed_by=self.reviewer)
        prior = GTINAssignment.objects.get()

        package = create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)
        target = create_variant_package_revision(
            variant_package_id=package.pk,
            product_variant_revision_id=self.package_revision.product_variant_revision_id,
            package_type_id=self.package_revision.package_type_id,
            name="مقصد انتقال", packaging_level="CASE", quantity="2", actor=self.editor
        )
        publish_revision_for_test(target)
        change = request_gtin_reassignment(
            assignment_id=prior.pk, target_revision_id=target.pk,
            requested_by=self.requester, reason="transfer",
        )
        GTINChangeRequest.objects.filter(pk=change.pk).update(
            status="APPROVED", reviewed_by=self.reviewer, reviewed_at=timezone.now(),
        )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                GTINAssignment.objects.create(
                    request=change, identifier=change.identifier,
                    package_revision=target, supersedes=None,
                )

    def test_database_rejects_second_initial_assignment_for_current_gtin(self):
        self._postgres_only()
        initial = request_gtin_assignment(
            gtin="00012345678905", target_revision_id=self.package_revision.pk,
            requested_by=self.requester, reason="initial",
        )
        approve_gtin_change_request(request_id=initial.pk, reviewed_by=self.reviewer)
        identifier = GTINIdentifier.objects.get(gtin14="00012345678905")

        package = create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)
        target = create_variant_package_revision(
            variant_package_id=package.pk,
            product_variant_revision_id=self.package_revision.product_variant_revision_id,
            package_type_id=self.package_revision.package_type_id,
            name="duplicate identifier target", packaging_level="CASE", quantity="2", actor=self.editor
        )
        publish_revision_for_test(target)
        duplicate = GTINChangeRequest.objects.create(
            action="ASSIGN", status="PENDING", identifier=identifier,
            target_revision=target, requested_by=self.requester,
            reason="attempt to assign an already-current GTIN again",
        )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                GTINChangeRequest.objects.filter(pk=duplicate.pk).update(
                    status="APPROVED", reviewed_by=self.reviewer,
                    reviewed_at=timezone.now(),
                )
        duplicate.refresh_from_db()
        self.assertEqual(duplicate.status, "PENDING")

    def test_database_rejects_approval_for_stale_prior_assignment(self):
        self._postgres_only()
        initial = request_gtin_assignment(
            gtin="00012345678905", target_revision_id=self.package_revision.pk,
            requested_by=self.requester, reason="initial",
        )
        approve_gtin_change_request(request_id=initial.pk, reviewed_by=self.reviewer)
        prior = GTINAssignment.objects.get()

        revoke = request_gtin_revocation(
            assignment_id=prior.pk, requested_by=self.requester, reason="retire old assignment",
        )
        approve_gtin_change_request(request_id=revoke.pk, reviewed_by=self.reviewer)
        self.assertFalse(GTINCurrentAssignment.objects.exists())

        package = create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)
        target = create_variant_package_revision(
            variant_package_id=package.pk,
            product_variant_revision_id=self.package_revision.product_variant_revision_id,
            package_type_id=self.package_revision.package_type_id,
            name="stale successor target", packaging_level="CASE", quantity="2", actor=self.editor
        )
        publish_revision_for_test(target)

        stale = GTINChangeRequest.objects.create(
            action="REASSIGN", status="PENDING",
            identifier=prior.identifier, target_revision=target,
            prior_assignment=prior, requested_by=self.requester,
            reason="attempt to reuse a no-longer-current assignment",
        )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                GTINChangeRequest.objects.filter(pk=stale.pk).update(
                    status="APPROVED", reviewed_by=self.reviewer,
                    reviewed_at=timezone.now(),
                )
        stale.refresh_from_db()
        self.assertEqual(stale.status, "PENDING")

    def test_database_rejects_audit_event_that_does_not_match_request_state(self):
        self._postgres_only()
        request = request_gtin_assignment(
            gtin="00012345678905", target_revision_id=self.package_revision.pk,
            requested_by=self.requester, reason="pending",
        )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                GTINChangeEvent.objects.create(
                    request=request, event_type="APPROVED",
                    actor=self.reviewer, note="forged",
                )

    def test_publishing_new_package_revision_does_not_transfer_gtin(self):
        self._postgres_only()
        request = request_gtin_assignment(
            gtin="00012345678905", target_revision_id=self.package_revision.pk,
            requested_by=self.requester, reason="initial",
        )
        approve_gtin_change_request(request_id=request.pk, reviewed_by=self.reviewer)
        newer = create_variant_package_revision(
            variant_package_id=self.package_revision.variant_package_id,
            product_variant_revision_id=self.package_revision.product_variant_revision_id,
            package_type_id=self.package_revision.package_type_id,
            name="نسخه جدید بسته", packaging_level="CONSUMER_UNIT", quantity="1", actor=self.editor
        )
        publish_revision_for_test(newer)
        current = GTINCurrentAssignment.objects.get()
        self.assertEqual(current.package_revision_id, self.package_revision.pk)
        self.assertNotEqual(current.package_revision_id, newer.pk)


class GTINUnicodeDigitValidationTests(GTINWorkflowTests):
    def test_only_ascii_and_explicitly_supported_digit_sets_are_accepted(self):
        with self.assertRaises(ValidationError):
            normalize_gtin("०००१२३४५६७८९०५")
        self.assertEqual(normalize_gtin("٠٠٠١٢٣٤٥٦٧٨٩٠٥"), "00012345678905")


class GTINLockOrderConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        if connection.vendor != "postgresql":
            self.skipTest("This GTIN lock-order test requires PostgreSQL row-level locking.")
        self.requester, self.reviewer, self.publisher = _fixture_governance_actors()
        category = Category.objects.create()
        category_revision = CategoryRevision.objects.create(
            category=category, revision_number=1, name="GTIN concurrency category",
        )
        publish_revision_for_test(category_revision)
        product = Product.objects.create(category=category)
        product_revision = ProductRevision.objects.create(
            product=product, category_revision=category_revision,
            revision_number=1, name="GTIN concurrency product",
        )
        # Keep both fixture objects on the test instance: the race test builds a second target explicitly.
        self.sale_unit = ensure_test_sale_unit()
        unit = self.sale_unit
        variant = ProductVariant.objects.create(product=product, sale_unit=unit)
        variant_revision = ProductVariantRevision.objects.create(
            product_variant=variant,
            product_revision=product_revision,
            sale_unit=unit,
            revision_number=1,
            minimum_quantity=Decimal("1"),
            sale_increment=Decimal("1"),
        )
        publish_revisions_for_test([product_revision, variant_revision])
        self.package_type = create_package_type(code="gtin-lock-order", name="GTIN lock order", actor=self.requester)
        package_type = self.package_type
        package = create_variant_package(
            product_variant_id=variant.pk, actor=self.requester,
        )
        package_revision = create_variant_package_revision(
            variant_package_id=package.pk,
            product_variant_revision_id=variant_revision.pk,
            package_type_id=package_type.pk,
            name="GTIN lock order package",
            packaging_level="CONSUMER_UNIT",
            quantity="1",
            actor=self.requester,
        )
        publish_revision_for_test(package_revision)
        initial = request_gtin_assignment(
            gtin="00012345678905",
            target_revision_id=package_revision.pk,
            requested_by=self.requester,
            reason="initial assignment",
        )
        approve_gtin_change_request(request_id=initial.pk, reviewed_by=self.reviewer)
        current = GTINCurrentAssignment.objects.get()
        self.pending_revoke = request_gtin_revocation(
            assignment_id=current.assignment_id,
            requested_by=self.requester,
            reason="concurrent revoke",
        )
        self.package_revision = package_revision

    def test_gtin_request_and_approval_do_not_invert_revision_assignment_current_locks(self):
        approval_assignment_locked = Event()
        allow_approval_to_continue = Event()
        outcomes = Queue()
        pid_queue = Queue()
        request_id = self.pending_revoke.pk
        assignment_id = self.pending_revoke.prior_assignment_id
        publisher_id = self.publisher.pk
        package_revision_id = self.package_revision.pk

        from catalog.services import gtin as gtin_service
        original_permissions = gtin_service.require_catalog_permissions

        def observe_permissions(actor, checks):
            checks = tuple(checks)
            result = original_permissions(actor, checks)
            if (
                current_thread().name == "gtin-approval-worker"
                and any(permission_code == "catalog.approve" for permission_code, _ in checks)
            ):
                approval_assignment_locked.set()
                if not allow_approval_to_continue.wait(timeout=15):
                    raise TimeoutError("Timed out releasing GTIN approval worker.")
            return result

        def approval_worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                actor = get_user_model().objects.get(pk=publisher_id)
                approve_gtin_change_request(request_id=request_id, reviewed_by=actor)
                outcomes.put(("approved", None))
            except BaseException as exc:
                outcomes.put(("approval_error", exc))
            finally:
                close_old_connections()

        def correction_worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    pid_queue.put(cursor.fetchone()[0])
                actor = get_user_model().objects.get(pk=publisher_id)
                request_gtin_correction(
                    assignment_id=assignment_id,
                    new_gtin="00012345678912",
                    requested_by=actor,
                    reason="concurrent correction",
                )
                outcomes.put(("correction_created", None))
            except BaseException as exc:
                outcomes.put(("correction_error", exc))
            finally:
                close_old_connections()

        approval_thread = Thread(
            target=approval_worker, name="gtin-approval-worker", daemon=True,
        )
        correction_thread = Thread(
            target=correction_worker, name="gtin-correction-worker", daemon=True,
        )
        with patch(
            "catalog.services.gtin.require_catalog_permissions",
            side_effect=observe_permissions,
        ):
            approval_thread.start()
            try:
                self.assertTrue(
                    approval_assignment_locked.wait(timeout=10),
                    "Approval did not lock its permission Assignment.",
                )
                correction_thread.start()
                correction_pid = pid_queue.get(timeout=10)
                waiting_on_lock = False
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                            [correction_pid],
                        )
                        row = cursor.fetchone()
                    if row and row[0] == "Lock":
                        waiting_on_lock = True
                        break
                    time.sleep(0.05)
                self.assertTrue(
                    waiting_on_lock,
                    "Concurrent GTIN request did not wait on the shared lock chain.",
                )
            finally:
                allow_approval_to_continue.set()

        approval_thread.join(timeout=25)
        correction_thread.join(timeout=25)
        self.assertFalse(approval_thread.is_alive(), "GTIN approval deadlocked.")
        self.assertFalse(correction_thread.is_alive(), "GTIN correction request deadlocked.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertTrue(any(kind == "approved" for kind, _ in results), results)
        correction_errors = [value for kind, value in results if kind == "correction_error"]
        self.assertEqual(len(correction_errors), 1, results)
        self.assertIsInstance(correction_errors[0], GTINCurrentAssignment.DoesNotExist)


    def test_direct_reassignment_approval_locks_revisions_before_current_assignment(self):
        cancel_gtin_change_request(
            request_id=self.pending_revoke.pk,
            requested_by=self.requester,
        )
        target_revision = create_variant_package_revision(
            variant_package_id=self.package_revision.variant_package_id,
            product_variant_revision_id=self.package_revision.product_variant_revision_id,
            package_type_id=self.package_revision.package_type_id,
            name="GTIN trigger lock-order target",
            packaging_level="CONSUMER_UNIT",
            quantity="1",
            actor=self.requester,
        )
        publish_revision_for_test(target_revision)
        pending = request_gtin_reassignment(
            assignment_id=GTINCurrentAssignment.objects.get().assignment_id,
            target_revision_id=target_revision.pk,
            requested_by=self.requester,
            reason="trigger lock-order race",
        )

        permission_locked = Event()
        release_service = Event()
        outcomes = Queue()
        approval_pid_queue = Queue()
        original_permissions = __import__(
            "catalog.services.gtin", fromlist=["require_catalog_permissions"]
        ).require_catalog_permissions

        def pause_after_permissions(actor, checks):
            result = original_permissions(actor, checks)
            if current_thread().name == "gtin-service-reassignment-worker":
                permission_locked.set()
                if not release_service.wait(timeout=15):
                    raise TimeoutError("Timed out releasing GTIN service reassignment.")
            return result

        def service_worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                actor = get_user_model().objects.get(pk=self.requester.pk)
                request_gtin_reassignment(
                    assignment_id=GTINCurrentAssignment.objects.get().assignment_id,
                    target_revision_id=target_revision.pk,
                    requested_by=actor,
                    reason="competing reassignment",
                )
                outcomes.put(("service_created", None))
            except BaseException as exc:
                outcomes.put(("service_error", exc))
            finally:
                close_old_connections()

        def direct_approval_worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    approval_pid_queue.put(cursor.fetchone()[0])
                    cursor.execute(
                        """
                        UPDATE catalog_gtinchangerequest
                           SET status = 'APPROVED',
                               reviewed_by_id = %s,
                               reviewed_at = CURRENT_TIMESTAMP,
                               review_note = 'direct SQL lock-order probe'
                         WHERE id = %s
                        """,
                        [self.reviewer.pk, pending.pk],
                    )
                outcomes.put(("sql_approved", None))
            except BaseException as exc:
                outcomes.put(("sql_error", exc))
            finally:
                close_old_connections()

        service_thread = Thread(
            target=service_worker, name="gtin-service-reassignment-worker", daemon=True,
        )
        approval_thread = Thread(
            target=direct_approval_worker, name="gtin-direct-approval-worker", daemon=True,
        )
        with patch(
            "catalog.services.gtin.require_catalog_permissions",
            side_effect=pause_after_permissions,
        ):
            service_thread.start()
            try:
                self.assertTrue(
                    permission_locked.wait(timeout=10),
                    "Service reassignment did not reach its post-Assignment barrier.",
                )
                approval_thread.start()
                approval_pid = approval_pid_queue.get(timeout=10)
                waiting_on_lock = False
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            SELECT wait_event_type, query
                              FROM pg_stat_activity
                             WHERE pid = %s
                            """,
                            [approval_pid],
                        )
                        row = cursor.fetchone()
                    if row and row[0] == "Lock" and "UPDATE catalog_gtinchangerequest" in row[1]:
                        waiting_on_lock = True
                        break
                    time.sleep(0.05)
                self.assertTrue(
                    waiting_on_lock,
                    "Direct approval did not wait on the service-held package revision.",
                )
            finally:
                release_service.set()

        service_thread.join(timeout=25)
        approval_thread.join(timeout=25)
        self.assertFalse(service_thread.is_alive(), "Service reassignment deadlocked.")
        self.assertFalse(approval_thread.is_alive(), "Direct approval deadlocked.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        service_errors = [value for kind, value in results if kind == "service_error"]
        self.assertEqual(len(service_errors), 1, results)
        self.assertIsInstance(service_errors[0], ValidationError)
        self.assertTrue(any(kind == "sql_approved" for kind, _ in results), results)
        pending.refresh_from_db()
        self.assertEqual(pending.status, "APPROVED")


    def test_concurrent_assignments_for_same_gtin_wait_on_pending_identifier_index(self):
        if connection.vendor != "postgresql":
            self.skipTest("Partial unique-index wait behavior requires PostgreSQL.")

        # Free the existing package revision so it can be one of two independent
        # targets for a new identifier.
        approve_gtin_change_request(
            request_id=self.pending_revoke.pk,
            reviewed_by=self.reviewer,
        )

        category = Category.objects.create()
        category_revision = CategoryRevision.objects.create(
            category=category,
            revision_number=1,
            name="GTIN race category",
        )
        publish_revision_for_test(category_revision)
        product = Product.objects.create(category=category)
        product_revision = ProductRevision.objects.create(
            product=product,
            category_revision=category_revision,
            revision_number=1,
            name="GTIN race product",
        )
        variant = ProductVariant.objects.create(
            product=product,
            sale_unit=self.sale_unit,
        )
        variant_revision = ProductVariantRevision.objects.create(
            product_variant=variant,
            product_revision=product_revision,
            sale_unit=self.sale_unit,
            revision_number=1,
            minimum_quantity=Decimal("1"),
            sale_increment=Decimal("1"),
        )
        publish_revisions_for_test([product_revision, variant_revision])
        package = create_variant_package(
            product_variant_id=variant.pk,
            actor=self.requester,
        )
        second_package_revision = create_variant_package_revision(
            variant_package_id=package.pk,
            product_variant_revision_id=variant_revision.pk,
            package_type_id=self.package_type.pk,
            name="GTIN race package",
            packaging_level="CONSUMER_UNIT",
            quantity="1",
            actor=self.requester,
        )
        publish_revision_for_test(second_package_revision)

        gtin = "00012345678912"
        identifier = GTINIdentifier.objects.create(
            gtin14=gtin,
            created_by=self.requester,
        )

        from catalog.services import gtin as gtin_service

        pending_barrier = Barrier(2)
        first_request_event = Event()
        release_first_request = Event()
        event_claim_lock = Lock()
        pids = Queue()
        outcomes = Queue()
        original_ensure_no_pending = gtin_service._ensure_no_pending
        original_event = gtin_service._event

        def synchronize_pending_check(*args, **kwargs):
            result = original_ensure_no_pending(*args, **kwargs)
            pending_barrier.wait(timeout=12)
            return result

        def pause_first_request_event(request, event_type, actor, note=""):
            result = original_event(request, event_type, actor, note)
            if event_type == "REQUESTED":
                with event_claim_lock:
                    should_pause = not first_request_event.is_set()
                    if should_pause:
                        first_request_event.set()
                if should_pause and not release_first_request.wait(timeout=15):
                    raise TimeoutError("Timed out releasing the first GTIN request transaction.")
            return result

        def worker(actor_id, target_revision_id):
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '10s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    pids.put(cursor.fetchone()[0])
                actor = get_user_model().objects.get(pk=actor_id)
                request = request_gtin_assignment(
                    gtin=gtin,
                    target_revision_id=target_revision_id,
                    requested_by=actor,
                    reason="Concurrent pending-identifier uniqueness proof",
                )
                outcomes.put(("created", request.pk))
            except IntegrityError as exc:
                outcomes.put(("duplicate", exc))
            except BaseException as exc:
                outcomes.put(("error", exc))
            finally:
                close_old_connections()

        first_thread = Thread(
            target=worker,
            args=(self.requester.pk, self.package_revision.pk),
            name="gtin-pending-identifier-first",
            daemon=True,
        )
        second_thread = Thread(
            target=worker,
            args=(self.publisher.pk, second_package_revision.pk),
            name="gtin-pending-identifier-second",
            daemon=True,
        )

        with (
            patch(
                "catalog.services.gtin._ensure_no_pending",
                side_effect=synchronize_pending_check,
            ),
            patch(
                "catalog.services.gtin._event",
                side_effect=pause_first_request_event,
            ),
        ):
            first_thread.start()
            second_thread.start()
            first_pid = pids.get(timeout=10)
            second_pid = pids.get(timeout=10)
            try:
                self.assertTrue(
                    first_request_event.wait(timeout=10),
                    "Neither GTIN request reached its post-insert event barrier.",
                )
                waiting_on_identifier_index = False
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline:
                    for pid in (first_pid, second_pid):
                        with connection.cursor() as cursor:
                            cursor.execute(
                                """
                                SELECT wait_event_type, query
                                  FROM pg_stat_activity
                                 WHERE pid = %s
                                """,
                                [pid],
                            )
                            row = cursor.fetchone()
                        if (
                            row
                            and row[0] == "Lock"
                            and "catalog_gtinchangerequest" in row[1]
                        ):
                            waiting_on_identifier_index = True
                            break
                    if waiting_on_identifier_index:
                        break
                    time.sleep(0.05)
                self.assertTrue(
                    waiting_on_identifier_index,
                    "The second request did not wait on the pending-identifier partial unique index.",
                )
            finally:
                release_first_request.set()

        first_thread.join(timeout=25)
        second_thread.join(timeout=25)
        self.assertFalse(first_thread.is_alive(), "First GTIN request transaction did not finish.")
        self.assertFalse(second_thread.is_alive(), "Second GTIN request transaction did not finish.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertEqual(sum(kind == "created" for kind, _ in results), 1, results)
        self.assertEqual(sum(kind == "duplicate" for kind, _ in results), 1, results)
        self.assertFalse(any(kind == "error" for kind, _ in results), results)
        self.assertEqual(
            GTINChangeRequest.objects.filter(
                identifier=identifier,
                status=GTINChangeRequest.Status.PENDING,
            ).count(),
            1,
        )
        self.assertEqual(
            GTINChangeEvent.objects.filter(
                request__identifier=identifier,
                event_type="REQUESTED",
            ).count(),
            1,
        )
