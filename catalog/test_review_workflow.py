from catalog.test_helpers import _fixture_governance_actors, ensure_test_catalog_permissions, publish_revision_for_test as publish_fixture_revision
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError, close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from queue import Queue
from threading import Event, Thread
import time

from catalog.models import (
    CatalogAuditEvent,
    CatalogReviewDecision,
    CatalogReviewRequest,
    CatalogRole,
    CatalogRoleAssignment,
    CatalogScope,
    Category,
    Product,
    ProductRevision,
    catalog_assignment_write,
    catalog_scope_write)
from catalog.services.revisions import create_category, create_category_revision
from catalog.services.review import (
    decide_catalog_review,
    start_catalog_review,
    submit_catalog_revision,
    withdraw_catalog_review)

User = get_user_model()


class CatalogReviewWorkflowTests(TestCase):
    def setUp(self):
        self.editor = User.objects.create_user("09120000101", password="test-only")
        self.admin = User.objects.create_user("09120000104", password="test-only")
        self.reviewer_one = User.objects.create_user("09120000102", password="test-only")
        self.reviewer_two = User.objects.create_user("09120000103", password="test-only")
        ensure_test_catalog_permissions()
        self.category = Category.objects.create()
        with catalog_scope_write():
            self.scope = CatalogScope.objects.create(scope_type="GLOBAL")
        with catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=self.editor, role=CatalogRole.EDITOR, scope=self.scope
            )
            CatalogRoleAssignment.objects.create(
                user=self.admin, role=CatalogRole.ADMIN, scope=self.scope
            )
            CatalogRoleAssignment.objects.create(
                user=self.reviewer_one, role=CatalogRole.REVIEWER, scope=self.scope
            )
            # This reviewer also creates a revision in the creator/reviewer
            # separation regression, so grant the independent editor role.
            CatalogRoleAssignment.objects.create(
                user=self.reviewer_one, role=CatalogRole.EDITOR, scope=self.scope
            )
            CatalogRoleAssignment.objects.create(
                user=self.reviewer_two, role=CatalogRole.REVIEWER, scope=self.scope
            )
        self.revision = create_category_revision(
            category_id=self.category.pk, name="دسته در انتظار بررسی", actor=self.editor
        )

    def _submit(self, **kwargs):
        values = {
            "revision": self.revision,
            "actor": self.editor,
            "reason": "بررسی صحت اطلاعات دسته",
        }
        values.update(kwargs)
        return submit_catalog_revision(**values)

    def _start(self, request):
        return start_catalog_review(request_id=request.pk, actor=self.reviewer_one)

    def test_submit_review_and_independent_approval(self):
        request = self._submit()
        self.assertEqual(request.status, CatalogReviewRequest.Status.SUBMITTED)
        self.assertEqual(request.category_revision_id, self.revision.pk)
        self.assertEqual(request.submitter_id, self.editor.pk)
        self.assertTrue(CatalogAuditEvent.objects.filter(
            action="REVISION_SUBMITTED", revision_id=self.revision.pk
        ).exists())
        self._start(request)
        decision = decide_catalog_review(
            request_id=request.pk, reviewer=self.reviewer_one,
            decision=CatalogReviewDecision.Decision.APPROVE)
        request.refresh_from_db()
        self.assertEqual(decision.request_id, request.pk)
        self.assertEqual(request.status, CatalogReviewRequest.Status.APPROVED)
        self.assertIsNotNone(request.decided_at)

    def test_submitter_cannot_review_own_revision(self):
        with catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=self.editor, role=CatalogRole.REVIEWER, scope=self.scope
            )
        request = self._submit()
        start_catalog_review(request_id=request.pk, actor=self.editor)
        with self.assertRaises(PermissionDenied):
            decide_catalog_review(
                request_id=request.pk, reviewer=self.editor,
                decision=CatalogReviewDecision.Decision.APPROVE)
        self.assertFalse(request.decisions.exists())

    def test_revision_creator_cannot_approve_when_another_user_submitted(self):
        created_by_reviewer = create_category_revision(
            category_id=self.category.pk, name="نسخه ساخته‌شده توسط بازبین",
            actor=self.reviewer_one)
        request = self._submit(revision=created_by_reviewer)
        start_catalog_review(request_id=request.pk, actor=self.reviewer_two)
        with self.assertRaises(PermissionDenied):
            decide_catalog_review(
                request_id=request.pk, reviewer=self.reviewer_one,
                decision=CatalogReviewDecision.Decision.APPROVE)

    def test_database_rejects_revision_creator_as_reviewer(self):
        created_by_reviewer = create_category_revision(
            category_id=self.category.pk, name="نسخه دیگر ساخته‌شده توسط بازبین",
            actor=self.reviewer_one)
        request = self._submit(revision=created_by_reviewer)
        start_catalog_review(request_id=request.pk, actor=self.reviewer_two)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO catalog_catalogreviewdecision "
                        "(request_id, reviewer_id, decision, comment, created_at) "
                        "VALUES (%s, %s, %s, %s, NOW())",
                        [request.pk, self.reviewer_one.pk, "APPROVE", ""])

    def test_editor_cannot_submit_merge_without_merge_request_permission(self):
        with self.assertRaises(PermissionDenied):
            self._submit(action=CatalogReviewRequest.Action.MERGE)
        self.assertFalse(CatalogReviewRequest.objects.filter(
            action=CatalogReviewRequest.Action.MERGE
        ).exists())

    def test_sensitive_action_requires_two_distinct_approvals(self):
        request = self._submit(actor=self.admin, action=CatalogReviewRequest.Action.MERGE)
        self.assertEqual(request.required_approvals, 2)
        self._start(request)
        decide_catalog_review(
            request_id=request.pk, reviewer=self.reviewer_one,
            decision=CatalogReviewDecision.Decision.APPROVE)
        request.refresh_from_db()
        self.assertEqual(request.status, CatalogReviewRequest.Status.IN_REVIEW)
        decide_catalog_review(
            request_id=request.pk, reviewer=self.reviewer_two,
            decision=CatalogReviewDecision.Decision.APPROVE)
        request.refresh_from_db()
        self.assertEqual(request.status, CatalogReviewRequest.Status.APPROVED)
        self.assertEqual(request.decisions.filter(decision="APPROVE").count(), 2)

    def test_same_reviewer_cannot_decide_twice(self):
        request = self._submit(actor=self.admin, action=CatalogReviewRequest.Action.MERGE)
        self._start(request)
        decide_catalog_review(
            request_id=request.pk, reviewer=self.reviewer_one,
            decision=CatalogReviewDecision.Decision.APPROVE)
        with self.assertRaises(IntegrityError):
            decide_catalog_review(
                request_id=request.pk, reviewer=self.reviewer_one,
                decision=CatalogReviewDecision.Decision.APPROVE)
        self.assertEqual(request.decisions.count(), 1)

    def test_rejection_is_terminal_and_audited(self):
        request = self._submit()
        self._start(request)
        decide_catalog_review(
            request_id=request.pk, reviewer=self.reviewer_one,
            decision=CatalogReviewDecision.Decision.REJECT,
            comment="اطلاعات ناقص است")
        request.refresh_from_db()
        self.assertEqual(request.status, CatalogReviewRequest.Status.REJECTED)
        self.assertTrue(CatalogAuditEvent.objects.filter(action="REVIEW_REJECT").exists())
        with self.assertRaises(ValidationError):
            decide_catalog_review(
                request_id=request.pk, reviewer=self.reviewer_two,
                decision=CatalogReviewDecision.Decision.APPROVE)

    def test_submitter_can_withdraw_pending_request(self):
        request = self._submit()
        withdrawn = withdraw_catalog_review(request_id=request.pk, actor=self.editor)
        self.assertEqual(withdrawn.status, CatalogReviewRequest.Status.WITHDRAWN)
        self.assertIsNotNone(withdrawn.decided_at)
        with self.assertRaises(ValidationError):
            start_catalog_review(request_id=request.pk, actor=self.reviewer_one)

    def test_other_user_cannot_withdraw_request(self):
        request = self._submit()
        with self.assertRaises(PermissionDenied):
            withdraw_catalog_review(request_id=request.pk, actor=self.reviewer_one)

    def test_sensitive_action_cannot_be_created_with_one_required_approval(self):
        invalid = CatalogReviewRequest(
            category_revision=self.revision,
            action=CatalogReviewRequest.Action.MERGE,
            submitter=self.editor,
            reason="sensitive",
            required_approvals=1,
            submitted_at=timezone.now())
        with self.assertRaises(ValidationError):
            invalid.save()

    def test_database_rejects_multiple_revision_targets(self):
        product = Product.objects.create(category=self.category)
        product_revision = ProductRevision.objects.create(
            product=product, category_revision=self.category.current_published_revision
            if self.category.current_published_revision_id else self._published_category_revision(),
            revision_number=1, name="محصول")
        invalid = CatalogReviewRequest(
            category_revision=self.revision,
            product_revision=product_revision,
            submitter=self.editor,
            reason="invalid target shape",
            submitted_at=timezone.now())
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CatalogReviewRequest.objects.bulk_create([invalid])

    def _published_category_revision(self):
        from catalog.models import CategoryRevision
        item = create_category_revision(
            category_id=self.category.pk, name="والد منتشرشده", actor=self.editor
        )
        return publish_fixture_revision(item)

    def test_database_rejects_self_approval_even_through_sql(self):
        request = self._submit()
        self._start(request)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO catalog_catalogreviewdecision "
                        "(request_id, reviewer_id, decision, comment, created_at) "
                        "VALUES (%s, %s, %s, %s, NOW())",
                        [request.pk, self.editor.pk, "APPROVE", ""])

    def test_database_rejects_approval_without_required_decisions(self):
        request = self._submit(actor=self.admin, action=CatalogReviewRequest.Action.MERGE)
        self._start(request)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_catalogreviewrequest "
                        "SET status = %s, decided_at = NOW() WHERE id = %s",
                        ["APPROVED", request.pk])

    def test_review_request_identity_is_immutable_in_database(self):
        request = self._submit()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_catalogreviewrequest SET reason = %s WHERE id = %s",
                        ["tampered", request.pk])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM catalog_catalogreviewrequest WHERE id = %s",
                        [request.pk])

    def test_review_decisions_are_append_only(self):
        request = self._submit()
        self._start(request)
        decision = decide_catalog_review(
            request_id=request.pk, reviewer=self.reviewer_one,
            decision=CatalogReviewDecision.Decision.APPROVE)
        with self.assertRaises(ValidationError):
            decision.save()
        with self.assertRaises(ValidationError):
            decision.delete()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_catalogreviewdecision SET comment = %s WHERE id = %s",
                        ["tampered", decision.pk])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM catalog_catalogreviewdecision WHERE id = %s",
                        [decision.pk])



class CatalogReviewRequestUniqueIndexConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.editor, _, _ = _fixture_governance_actors()
        self.category = create_category(actor=self.editor)
        self.revision = create_category_revision(
            category_id=self.category.pk,
            name="Concurrent review-request target",
            actor=self.editor,
        )

    def _request(self):
        return CatalogReviewRequest(
            category_revision_id=self.revision.pk,
            action=CatalogReviewRequest.Action.PUBLISH,
            status=CatalogReviewRequest.Status.SUBMITTED,
            submitter_id=self.editor.pk,
            reason="Concurrent unique-index proof",
            required_approvals=1,
            submitted_at=timezone.now(),
        )

    def test_concurrent_review_requests_wait_then_unique_index_rejects_duplicate(self):
        if connection.vendor != "postgresql":
            self.skipTest("Partial unique-index wait behavior requires PostgreSQL.")

        first_inserted = Event()
        release_first = Event()
        second_pid = Queue()
        outcomes = Queue()

        def first_worker():
            close_old_connections()
            try:
                with transaction.atomic():
                    CatalogReviewRequest.objects.bulk_create([self._request()])
                    first_inserted.set()
                    if not release_first.wait(timeout=15):
                        raise TimeoutError("Timed out releasing the first review-request insert.")
                outcomes.put(("first_committed", None))
            except BaseException as exc:
                outcomes.put(("first_error", exc))
            finally:
                close_old_connections()

        def second_worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '10s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    second_pid.put(cursor.fetchone()[0])
                if not first_inserted.wait(timeout=10):
                    raise TimeoutError("The first review-request insert did not start.")
                try:
                    with transaction.atomic():
                        CatalogReviewRequest.objects.bulk_create([self._request()])
                except IntegrityError:
                    outcomes.put(("second_rejected", None))
                else:
                    outcomes.put(("second_created", None))
            except BaseException as exc:
                outcomes.put(("second_error", exc))
            finally:
                close_old_connections()

        first_thread = Thread(target=first_worker, name="review-request-first", daemon=True)
        second_thread = Thread(target=second_worker, name="review-request-second", daemon=True)
        first_thread.start()
        try:
            self.assertTrue(
                first_inserted.wait(timeout=10),
                "The first transaction did not insert its review request.",
            )
            second_thread.start()
            pid = second_pid.get(timeout=5)

            deadline = time.monotonic() + 8
            waiting_on_unique_index = False
            while time.monotonic() < deadline:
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
                    and "catalog_catalogreviewrequest" in row[1]
                ):
                    waiting_on_unique_index = True
                    break
                time.sleep(0.05)

            self.assertTrue(
                waiting_on_unique_index,
                "The second review request did not wait on the conflicting partial unique-index entry.",
            )
        finally:
            release_first.set()

        first_thread.join(timeout=20)
        second_thread.join(timeout=20)
        self.assertFalse(first_thread.is_alive(), "First review-request transaction did not finish.")
        self.assertFalse(second_thread.is_alive(), "Second review-request transaction did not finish.")

        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertIn(("first_committed", None), results)
        self.assertIn(("second_rejected", None), results)
        self.assertEqual(
            CatalogReviewRequest.objects.filter(category_revision=self.revision).count(),
            1,
        )
