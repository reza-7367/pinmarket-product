from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, close_old_connections, connection, connections, transaction
from django.test import TestCase, TransactionTestCase
from queue import Queue
from threading import Event, Thread
import time
from unittest.mock import patch

from catalog.models import (
    CatalogAuditEvent,
    CatalogOutboxEvent,
    CatalogReviewDecision,
    CatalogReviewRequest,
    CatalogRole,
    CatalogRoleAssignment,
    CatalogScope,
    Product,
    ProductModel,
    ProductVariant,
    ProductRevision,
    Category,
    catalog_assignment_write,
    catalog_scope_write,
)
from catalog.services.lifecycle import identity_chain_is_active, lock_identity_chain
from catalog.services.review import (
    decide_catalog_review,
    start_catalog_review,
    submit_catalog_identity_lifecycle,
    withdraw_catalog_review,
)
from catalog.services.revisions import (
    create_category_revision,
    create_product_model,
    create_product_revision,
    create_product_variant,
    create_product_variant_revision,
)
from catalog.services.relationships import create_product_relationship_revision
from catalog.services.publication import create_catalog_publication_group, publish_catalog_publication_group
from catalog.services.review import submit_catalog_revision
from catalog.test_helpers import ensure_test_catalog_permissions, publish_revision_for_test, publish_revisions_for_test
from measurement.models import SaleUnit


User = get_user_model()


class CatalogIdentityLifecycleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_test_catalog_permissions()
        cls.submitter = User.objects.create_user("09170000101", password="test-only")
        cls.reviewer_one = User.objects.create_user("09170000102", password="test-only")
        cls.reviewer_two = User.objects.create_user("09170000103", password="test-only")
        cls.creator = User.objects.create_user("09170000104", password="test-only")
        with catalog_scope_write():
            cls.global_scope = CatalogScope.objects.create(scope_type="GLOBAL")
        with catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=cls.submitter, role=CatalogRole.ADMIN, scope=cls.global_scope
            )
            CatalogRoleAssignment.objects.create(
                user=cls.reviewer_one, role=CatalogRole.REVIEWER, scope=cls.global_scope
            )
            CatalogRoleAssignment.objects.create(
                user=cls.reviewer_two, role=CatalogRole.REVIEWER, scope=cls.global_scope
            )
            CatalogRoleAssignment.objects.create(
                user=cls.creator, role=CatalogRole.EDITOR, scope=cls.global_scope
            )

    def setUp(self):
        self.category = Category.objects.create(created_by=self.creator)
        self.product = Product.objects.create(category=self.category, created_by=self.creator)
        self.product_model = ProductModel.objects.create(
            product=self.product, created_by=self.creator
        )
        self.variant = ProductVariant.objects.create(
            product=self.product,
            product_model=self.product_model,
            sale_unit=SaleUnit.objects.get(measurement_unit__code="ea"),
            created_by=self.creator,
        )

    def _submit(self, identity, action=CatalogReviewRequest.Action.RETIRE):
        return submit_catalog_identity_lifecycle(
            identity=identity,
            actor=self.submitter,
            reason="بازبینی چرخه عمر هویت در کاتالوگ",
            action=action,
        )

    def _apply(self, identity, action=CatalogReviewRequest.Action.RETIRE):
        request = self._submit(identity, action)
        start_catalog_review(request_id=request.pk, actor=self.reviewer_one)
        first = decide_catalog_review(
            request_id=request.pk,
            reviewer=self.reviewer_one,
            decision=CatalogReviewDecision.Decision.APPROVE,
        )
        request.refresh_from_db()
        identity.refresh_from_db()
        self.assertEqual(request.status, CatalogReviewRequest.Status.IN_REVIEW)
        self.assertEqual(identity.lifecycle_status, "ACTIVE" if action == CatalogReviewRequest.Action.RETIRE else "RETIRED")
        second = decide_catalog_review(
            request_id=request.pk,
            reviewer=self.reviewer_two,
            decision=CatalogReviewDecision.Decision.APPROVE,
        )
        request.refresh_from_db()
        identity.refresh_from_db()
        self.assertEqual(request.status, CatalogReviewRequest.Status.APPLIED)
        self.assertEqual(
            identity.lifecycle_status,
            "RETIRED" if action == CatalogReviewRequest.Action.RETIRE else "ACTIVE",
        )
        self.assertIsNotNone(identity.lifecycle_changed_at)
        self.assertEqual(identity.lifecycle_changed_by_id, self.reviewer_two.pk)
        self.assertEqual(request.decisions.filter(decision="APPROVE").count(), 2)
        return request, first, second


    def _published_product(self, name):
        category = Category.objects.create(created_by=self.creator)
        category_revision = create_category_revision(
            category_id=category.pk, name="دسته آزمون", actor=self.creator
        )
        publish_revision_for_test(category_revision)
        product = Product.objects.create(category=category, created_by=self.creator)
        revision = create_product_revision(
            product_id=product.pk,
            category_revision_id=category_revision.pk,
            name=name,
            actor=self.creator,
        )
        variant = create_product_variant(
            product_id=product.pk,
            sale_unit_id=SaleUnit.objects.get(measurement_unit__code="ea").pk,
            actor=self.creator,
        )
        variant_revision = create_product_variant_revision(
            product_variant_id=variant.pk,
            product_revision_id=revision.pk,
            minimum_quantity="1",
            sale_increment="1",
            actor=self.creator,
        )
        # Product and variant revisions must be published as one dependency
        # group because each publication validates the other side.
        publish_revisions_for_test([revision, variant_revision])
        return product, revision

    def test_revision_creation_is_blocked_for_retired_product(self):
        product, published_revision = self._published_product("محصول پایه")
        self._apply(product)
        with self.assertRaises(ValidationError):
            create_product_revision(
                product_id=product.pk,
                category_revision_id=published_revision.category_revision_id,
                name="نسخه جدید پس از بازنشستگی",
                actor=self.submitter,
            )

    def test_database_blocks_direct_revision_insert_for_retired_product(self):
        product, published_revision = self._published_product("محصول پایه")
        self._apply(product)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                ProductRevision.objects.create(
                    product=product,
                    category_revision=published_revision.category_revision,
                    revision_number=published_revision.revision_number + 1,
                    name="نسخه مستقیم غیرمجاز",
                    created_by=self.creator,
                )

    def test_relationship_creation_rejects_retired_endpoint(self):
        source, source_revision = self._published_product("محصول بازنشسته")
        target, target_revision = self._published_product("محصول فعال")
        self._apply(source)
        with self.assertRaises(ValidationError):
            create_product_relationship_revision(
                relationship_type="RELATED_TO",
                source_level="PRODUCT",
                source_identity_id=source.pk,
                source_revision_id=source_revision.pk,
                target_level="PRODUCT",
                target_identity_id=target.pk,
                target_revision_id=target_revision.pk,
                actor=self.submitter,
            )

    def test_publication_rechecks_endpoint_lifecycle_after_group_creation(self):
        source, source_revision = self._published_product("محصول الف")
        target, target_revision = self._published_product("محصول ب")
        relationship_revision = create_product_relationship_revision(
            relationship_type="RELATED_TO",
            source_level="PRODUCT",
            source_identity_id=source.pk,
            source_revision_id=source_revision.pk,
            target_level="PRODUCT",
            target_identity_id=target.pk,
            target_revision_id=target_revision.pk,
            actor=self.submitter,
        )
        request = submit_catalog_revision(
            revision=relationship_revision,
            actor=self.submitter,
            reason="بررسی رابطه",
        )
        start_catalog_review(request_id=request.pk, actor=self.reviewer_one)
        decide_catalog_review(
            request_id=request.pk,
            reviewer=self.reviewer_one,
            decision=CatalogReviewDecision.Decision.APPROVE,
        )
        group = create_catalog_publication_group(
            actor=self.submitter, review_request_ids=[request.pk]
        )
        self._apply(source)
        with self.assertRaises(ValidationError):
            publish_catalog_publication_group(
                group_id=group.pk, actor=self.submitter
            )
        relationship_revision.refresh_from_db()
        self.assertEqual(relationship_revision.status, "DRAFT")

    def test_retirement_requires_two_approvals_and_writes_audit_and_outbox(self):
        request, _, _ = self._apply(self.product)
        self.assertTrue(CatalogAuditEvent.objects.filter(
            action="PRODUCT_RETIRED",
            entity_type="catalog.product",
            entity_id=self.product.pk,
            before_state__contains={"lifecycle_status": "ACTIVE"},
            after_state__contains={"lifecycle_status": "RETIRED"},
        ).exists())
        self.assertTrue(CatalogOutboxEvent.objects.filter(
            event_type="catalog.product.retired.v1",
            aggregate_type="catalog.product",
            aggregate_id=self.product.pk,
            payload__data__request_id=request.pk,
        ).exists())

    def test_identity_creator_cannot_approve_even_when_not_submitter(self):
        with catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=self.creator, role=CatalogRole.REVIEWER, scope=self.global_scope
            )
        request = self._submit(self.product)
        start_catalog_review(request_id=request.pk, actor=self.reviewer_one)
        with self.assertRaises(PermissionDenied):
            decide_catalog_review(
                request_id=request.pk,
                reviewer=self.creator,
                decision=CatalogReviewDecision.Decision.APPROVE,
            )
        self.assertFalse(request.decisions.exists())

    def test_identity_creator_is_rejected_by_postgresql_decision_guard(self):
        with catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=self.creator, role=CatalogRole.REVIEWER, scope=self.global_scope
            )
        request = self._submit(self.product)
        start_catalog_review(request_id=request.pk, actor=self.reviewer_one)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO catalog_catalogreviewdecision "
                        "(request_id, reviewer_id, decision, comment, created_at) "
                        "VALUES (%s, %s, %s, %s, NOW())",
                        [request.pk, self.creator.pk, "APPROVE", ""],
                    )

    def test_recovery_and_repeated_retirement_cycles_are_supported(self):
        self._apply(self.product, CatalogReviewRequest.Action.RETIRE)
        self._apply(self.product, CatalogReviewRequest.Action.RECOVER)
        self._apply(self.product, CatalogReviewRequest.Action.RETIRE)
        self.assertEqual(
            CatalogReviewRequest.objects.filter(
                product_identity=self.product,
                status=CatalogReviewRequest.Status.APPLIED,
            ).count(),
            3,
        )

    def test_only_one_active_lifecycle_request_per_identity(self):
        first = self._submit(self.product)
        with self.assertRaises(ValidationError):
            self._submit(self.product)
        withdraw_catalog_review(request_id=first.pk, actor=self.submitter)
        second = self._submit(self.product)
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(second.status, CatalogReviewRequest.Status.SUBMITTED)

    def test_parent_retirement_changes_effective_state_without_mutating_children(self):
        self._apply(self.product)
        self.product_model.refresh_from_db()
        self.variant.refresh_from_db()
        self.assertEqual(self.product_model.lifecycle_status, "ACTIVE")
        self.assertEqual(self.variant.lifecycle_status, "ACTIVE")
        self.assertFalse(identity_chain_is_active(self.product_model))
        self.assertFalse(identity_chain_is_active(self.variant))

        self._apply(self.product, CatalogReviewRequest.Action.RECOVER)
        self.assertTrue(identity_chain_is_active(self.product_model))
        self.assertTrue(identity_chain_is_active(self.variant))

    def test_independently_retired_child_stays_retired_after_parent_recovery(self):
        self._apply(self.product_model)
        self.assertFalse(identity_chain_is_active(self.variant))
        self._apply(self.product)
        self._apply(self.product, CatalogReviewRequest.Action.RECOVER)
        self.assertTrue(identity_chain_is_active(self.product))
        self.assertFalse(identity_chain_is_active(self.product_model))
        self.assertFalse(identity_chain_is_active(self.variant))

    def test_new_child_identity_is_blocked_under_retired_parent(self):
        self._apply(self.product)
        with self.assertRaises(ValidationError):
            create_product_model(product_id=self.product.pk, actor=self.submitter)

    def test_database_rejects_direct_applied_transition(self):
        request = self._submit(self.product)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_catalogreviewrequest "
                        "SET status = 'APPLIED', decided_at = NOW() WHERE id = %s",
                        [request.pk],
                    )

    def test_database_blocks_direct_lifecycle_status_update(self):
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_product "
                        "SET lifecycle_status = 'RETIRED', lifecycle_changed_at = NOW(), "
                        "lifecycle_changed_by_id = %s WHERE id = %s",
                        [self.submitter.pk, self.product.pk],
                    )

    def test_database_blocks_direct_child_identity_insert_under_retired_parent(self):
        self._apply(self.product)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO catalog_productmodel "
                        "(product_id, created_at, created_by_id, current_published_revision_id, "
                        "lifecycle_status, lifecycle_changed_at, lifecycle_changed_by_id) "
                        "VALUES (%s, NOW(), %s, NULL, 'ACTIVE', NULL, NULL)",
                        [self.product.pk, self.submitter.pk],
                    )


class CatalogIdentityLifecycleConcurrencyTests(TransactionTestCase):
    """Exercise retirement against child creation using independent PostgreSQL connections."""

    reset_sequences = True

    def setUp(self):
        if connection.vendor != "postgresql":
            self.skipTest("This concurrency test requires PostgreSQL row-level locking.")

        ensure_test_catalog_permissions()
        self.submitter = User.objects.create_user("09170000901", password="test-only")
        self.reviewer_one = User.objects.create_user("09170000902", password="test-only")
        self.reviewer_two = User.objects.create_user("09170000903", password="test-only")
        self.creator = User.objects.create_user("09170000904", password="test-only")
        with catalog_scope_write():
            scope = CatalogScope.objects.create(scope_type="GLOBAL")
        with transaction.atomic(), catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=self.submitter, role=CatalogRole.ADMIN, scope=scope
            )
            CatalogRoleAssignment.objects.create(
                user=self.reviewer_one, role=CatalogRole.REVIEWER, scope=scope
            )
            CatalogRoleAssignment.objects.create(
                user=self.reviewer_two, role=CatalogRole.REVIEWER, scope=scope
            )
        self.category = Category.objects.create(created_by=self.creator)
        self.product = Product.objects.create(category=self.category, created_by=self.creator)
        request = submit_catalog_identity_lifecycle(
            identity=self.product,
            actor=self.submitter,
            reason="آزمون رقابت بازنشستگی و ایجاد مدل",
            action=CatalogReviewRequest.Action.RETIRE,
        )
        start_catalog_review(request_id=request.pk, actor=self.reviewer_one)
        decide_catalog_review(
            request_id=request.pk,
            reviewer=self.reviewer_one,
            decision=CatalogReviewDecision.Decision.APPROVE,
        )
        request.refresh_from_db()
        self.assertEqual(request.status, CatalogReviewRequest.Status.IN_REVIEW)
        self.request_id = request.pk

    def test_retirement_lock_prevents_child_creation_after_retirement_commits(self):
        identity_locked = Event()
        release_retirement = Event()
        child_creation_started = Event()
        child_backend_pids = Queue()
        outcomes = Queue()
        product_id = self.product.pk
        request_id = self.request_id
        reviewer_id = self.reviewer_two.pk
        actor_id = self.submitter.pk
        real_lock_identity_chain = lock_identity_chain

        def pause_after_identity_lock(identity):
            locked = real_lock_identity_chain(identity)
            identity_locked.set()
            if not release_retirement.wait(timeout=20):
                raise TimeoutError("Timed out waiting to release the retirement transaction.")
            return locked

        def approve_retirement():
            close_old_connections()
            try:
                reviewer = User.objects.get(pk=reviewer_id)
                with patch(
                    "catalog.services.lifecycle.lock_identity_chain",
                    side_effect=pause_after_identity_lock,
                ):
                    decide_catalog_review(
                        request_id=request_id,
                        reviewer=reviewer,
                        decision=CatalogReviewDecision.Decision.APPROVE,
                    )
                outcomes.put(("retired", None))
            except BaseException as exc:
                outcomes.put(("retirement_error", exc))
            finally:
                close_old_connections()

        def create_child_model():
            close_old_connections()
            try:
                actor = User.objects.get(pk=actor_id)
                worker_connection = connections["default"]
                worker_connection.ensure_connection()
                # Query PostgreSQL for the backend PID instead of relying on
                # driver-specific connection APIs (psycopg2 vs psycopg3).
                with worker_connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    child_backend_pids.put(cursor.fetchone()[0])
                child_creation_started.set()
                create_product_model(product_id=product_id, actor=actor)
                outcomes.put(("created", None))
            except BaseException as exc:
                outcomes.put(("creation_error", exc))
                child_creation_started.set()
            finally:
                close_old_connections()

        retirement_thread = Thread(target=approve_retirement, daemon=True)
        creation_thread = Thread(target=create_child_model, daemon=True)
        retirement_thread.start()
        try:
            self.assertTrue(
                identity_locked.wait(timeout=15),
                "Retirement did not acquire the Product row lock.",
            )
            creation_thread.start()
            self.assertTrue(
                child_creation_started.wait(timeout=10),
                "Child creation did not start.",
            )
            child_pid = child_backend_pids.get(timeout=5)
            deadline = time.monotonic() + 10
            waiting_on_lock = False
            while time.monotonic() < deadline:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                        [child_pid],
                    )
                    row = cursor.fetchone()
                if row and row[0] == "Lock":
                    waiting_on_lock = True
                    break
                time.sleep(0.05)
            self.assertTrue(
                waiting_on_lock,
                "Child creation never entered a PostgreSQL lock wait while retirement held the Product row.",
            )
        finally:
            # Never leave the retirement worker holding a row lock if an
            # orchestration assertion fails.
            release_retirement.set()

        retirement_thread.join(timeout=30)
        creation_thread.join(timeout=30)
        self.assertFalse(retirement_thread.is_alive(), "Retirement thread did not finish.")
        self.assertFalse(creation_thread.is_alive(), "Child creation thread did not finish.")

        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertIn(("retired", None), results, results)
        creation_errors = [value for kind, value in results if kind == "creation_error"]
        self.assertEqual(len(creation_errors), 1, results)
        self.assertIsInstance(creation_errors[0], ValidationError)

        self.product.refresh_from_db()
        self.assertEqual(self.product.lifecycle_status, "RETIRED")
        self.assertFalse(ProductModel.objects.filter(product_id=product_id).exists())
        request = CatalogReviewRequest.objects.get(pk=request_id)
        self.assertEqual(request.status, CatalogReviewRequest.Status.APPLIED)

