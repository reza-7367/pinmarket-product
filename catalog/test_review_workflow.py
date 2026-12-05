from catalog.test_helpers import _fixture_governance_actors, ensure_test_catalog_permissions, publish_revision_for_test as publish_fixture_revision
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError, close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from queue import Queue
from unittest.mock import patch
from threading import Event, Thread, current_thread
import time

from catalog.models import (
    CatalogAuditEvent,
    CatalogOutboxEvent,
    CatalogPublicationGroup,
    CatalogPublicationGroupMember,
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
from catalog.services.publication import create_catalog_publication_group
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



class CatalogReviewPublicationRaceConcurrencyTests(TransactionTestCase):
    """Prove review decisions/withdrawal serialize with publication-group creation."""

    def setUp(self):
        if connection.vendor != "postgresql":
            self.skipTest("Review/publication row-lock schedules require PostgreSQL.")
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        self.category = create_category(actor=self.editor)
        self.revision = create_category_revision(
            category_id=self.category.pk,
            name="Review publication race category",
            actor=self.editor,
        )
        self.request = submit_catalog_revision(
            revision=self.revision,
            actor=self.editor,
            reason="Deterministic review/publication race proof.",
        )
        start_catalog_review(request_id=self.request.pk, actor=self.reviewer)

    def _run_lock_race(self, *, first_name, first_operation, second_name, second_operation):
        first_locked = Event()
        release_first = Event()
        second_pid = Queue()
        outcomes = Queue()
        original_select_for_update = CatalogReviewRequest.objects.select_for_update

        class ObservedQuerySet:
            def __init__(self, queryset):
                self.queryset = queryset

            def _after_lock(self):
                first_locked.set()
                if not release_first.wait(timeout=15):
                    raise TimeoutError("Timed out releasing the first ReviewRequest lock.")

            def get(self, *args, **kwargs):
                result = self.queryset.get(*args, **kwargs)
                self._after_lock()
                return result

            def __iter__(self):
                rows = list(self.queryset)
                self._after_lock()
                return iter(rows)

            def __getattr__(self, name):
                value = getattr(self.queryset, name)
                if callable(value):
                    def invoke(*args, **kwargs):
                        result = value(*args, **kwargs)
                        if hasattr(result, "_fetch_all"):
                            return ObservedQuerySet(result)
                        return result
                    return invoke
                if hasattr(value, "_fetch_all"):
                    return ObservedQuerySet(value)
                return value

        def observe_select_for_update(*args, **kwargs):
            queryset = original_select_for_update(*args, **kwargs)
            if current_thread().name == first_name:
                return ObservedQuerySet(queryset)
            return queryset

        def worker(name, operation, report_pid=False):
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    pid = cursor.fetchone()[0]
                if report_pid:
                    second_pid.put(pid)
                result = operation()
                outcomes.put((name, "ok", result))
            except BaseException as exc:
                outcomes.put((name, "error", exc))
            finally:
                close_old_connections()

        first_thread = Thread(
            target=worker,
            args=(first_name, first_operation),
            name=first_name,
            daemon=True,
        )
        second_thread = Thread(
            target=worker,
            args=(second_name, second_operation, True),
            name=second_name,
            daemon=True,
        )

        with patch.object(
            CatalogReviewRequest.objects,
            "select_for_update",
            side_effect=observe_select_for_update,
        ):
            first_thread.start()
            try:
                self.assertTrue(
                    first_locked.wait(timeout=10),
                    f"{first_name} did not acquire the ReviewRequest row lock.",
                )
                second_thread.start()
                pid = second_pid.get(timeout=5)
                deadline = time.monotonic() + 10
                observed_lock_wait = False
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
                        activity = cursor.fetchone()
                    if (
                        activity
                        and activity[0] == "Lock"
                        and "catalog_catalogreviewrequest" in activity[1]
                    ):
                        observed_lock_wait = True
                        break
                    time.sleep(0.05)
                self.assertTrue(
                    observed_lock_wait,
                    f"{second_name} did not actually wait on the ReviewRequest row.",
                )
            finally:
                release_first.set()

        first_thread.join(timeout=20)
        second_thread.join(timeout=20)
        self.assertFalse(first_thread.is_alive(), f"{first_name} did not terminate.")
        self.assertFalse(second_thread.is_alive(), f"{second_name} did not terminate.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        return {name: (status, value) for name, status, value in results}

    def _approve(self):
        actor = User.objects.get(pk=self.reviewer.pk)
        return decide_catalog_review(
            request_id=self.request.pk,
            reviewer=actor,
            decision=CatalogReviewDecision.Decision.APPROVE,
        )

    def _withdraw(self):
        actor = User.objects.get(pk=self.editor.pk)
        return withdraw_catalog_review(request_id=self.request.pk, actor=actor)

    def _create_group(self):
        actor = User.objects.get(pk=self.publisher.pk)
        return create_catalog_publication_group(
            actor=actor,
            review_request_ids=[self.request.pk],
        )

    def _assert_event_pair(self, *, action, event_type, entity_type, entity_id, expected_count):
        audit_query = CatalogAuditEvent.objects.filter(action=action)
        outbox_query = CatalogOutboxEvent.objects.filter(event_type=event_type)
        if expected_count:
            audit_query = audit_query.filter(entity_type=entity_type, entity_id=entity_id)
            outbox_query = outbox_query.filter(
                aggregate_type=entity_type, aggregate_id=entity_id,
            )
        audits = list(audit_query)
        outbox = list(outbox_query)
        self.assertEqual(len(audits), expected_count, (action, audits))
        self.assertEqual(len(outbox), expected_count, (event_type, outbox))
        if expected_count:
            self.assertEqual(len(audits), 1)
            self.assertEqual(len(outbox), 1)
            self.assertEqual(outbox[0].event_id, audits[0].event_id)
            self.assertEqual(outbox[0].payload["audit_event_id"], audits[0].pk)
            self.assertEqual(outbox[0].payload["event_type"], event_type)
        return audits, outbox

    def test_decision_wins_then_waiting_group_creation_succeeds_atomically(self):
        results = self._run_lock_race(
            first_name="review-decision-first",
            first_operation=self._approve,
            second_name="publication-group-second",
            second_operation=self._create_group,
        )
        self.assertEqual(results["review-decision-first"][0], "ok", results)
        self.assertEqual(results["publication-group-second"][0], "ok", results)

        self.request.refresh_from_db()
        self.assertEqual(self.request.status, CatalogReviewRequest.Status.APPROVED)
        self.assertEqual(self.request.decisions.filter(
            decision=CatalogReviewDecision.Decision.APPROVE
        ).count(), 1)
        self.assertEqual(CatalogPublicationGroup.objects.count(), 1)
        group = CatalogPublicationGroup.objects.get()
        self.assertEqual(
            list(CatalogPublicationGroupMember.objects.filter(
                group=group,
            ).values_list("review_request_id", flat=True)),
            [self.request.pk],
        )
        decision = self.request.decisions.get(
            decision=CatalogReviewDecision.Decision.APPROVE,
        )
        _, approval_outbox = self._assert_event_pair(
            action="REVIEW_APPROVE",
            event_type="catalog.review.approve.v1",
            entity_type="catalog.category",
            entity_id=self.category.pk,
            expected_count=1,
        )
        self.assertEqual(
            approval_outbox[0].payload["data"]["decision_id"], decision.pk,
        )
        _, group_outbox = self._assert_event_pair(
            action="PUBLICATION_GROUP_CREATED",
            event_type="catalog.publication_group.created.v1",
            entity_type="catalog.catalogpublicationgroup",
            entity_id=group.pk,
            expected_count=1,
        )
        self.assertEqual(
            group_outbox[0].payload["data"]["review_request_ids"], [self.request.pk],
        )

    def test_group_creation_wins_then_waiting_decision_approves_after_rejection(self):
        results = self._run_lock_race(
            first_name="publication-group-first",
            first_operation=self._create_group,
            second_name="review-decision-second",
            second_operation=self._approve,
        )
        self.assertEqual(results["publication-group-first"][0], "error", results)
        self.assertIsInstance(results["publication-group-first"][1], ValidationError)
        self.assertEqual(results["review-decision-second"][0], "ok", results)

        self.request.refresh_from_db()
        self.assertEqual(self.request.status, CatalogReviewRequest.Status.APPROVED)
        self.assertEqual(self.request.decisions.filter(
            decision=CatalogReviewDecision.Decision.APPROVE
        ).count(), 1)
        self.assertEqual(CatalogPublicationGroup.objects.count(), 0)
        self.assertEqual(CatalogPublicationGroupMember.objects.count(), 0)
        decision = self.request.decisions.get(
            decision=CatalogReviewDecision.Decision.APPROVE,
        )
        _, approval_outbox = self._assert_event_pair(
            action="REVIEW_APPROVE",
            event_type="catalog.review.approve.v1",
            entity_type="catalog.category",
            entity_id=self.category.pk,
            expected_count=1,
        )
        self.assertEqual(
            approval_outbox[0].payload["data"]["decision_id"], decision.pk,
        )
        self._assert_event_pair(
            action="PUBLICATION_GROUP_CREATED",
            event_type="catalog.publication_group.created.v1",
            entity_type="catalog.catalogpublicationgroup",
            entity_id=0,
            expected_count=0,
        )

    def test_withdrawal_wins_then_waiting_group_creation_rejects_withdrawn_request(self):
        results = self._run_lock_race(
            first_name="review-withdrawal-first",
            first_operation=self._withdraw,
            second_name="publication-group-after-withdrawal",
            second_operation=self._create_group,
        )
        self.assertEqual(results["review-withdrawal-first"][0], "ok", results)
        self.assertEqual(results["publication-group-after-withdrawal"][0], "error", results)
        self.assertIsInstance(results["publication-group-after-withdrawal"][1], ValidationError)

        self.request.refresh_from_db()
        self.assertEqual(self.request.status, CatalogReviewRequest.Status.WITHDRAWN)
        self.assertEqual(self.request.decisions.count(), 0)
        self.assertEqual(CatalogPublicationGroup.objects.count(), 0)
        self.assertEqual(CatalogPublicationGroupMember.objects.count(), 0)
        _, withdrawal_outbox = self._assert_event_pair(
            action="REVIEW_WITHDRAWN",
            event_type="catalog.review.withdrawn.v1",
            entity_type="catalog.category",
            entity_id=self.category.pk,
            expected_count=1,
        )
        self.assertEqual(
            withdrawal_outbox[0].payload["data"]["review_request_id"], self.request.pk,
        )
        self._assert_event_pair(
            action="PUBLICATION_GROUP_CREATED",
            event_type="catalog.publication_group.created.v1",
            entity_type="catalog.catalogpublicationgroup",
            entity_id=0,
            expected_count=0,
        )
