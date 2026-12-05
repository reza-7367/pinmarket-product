from django.core.exceptions import ValidationError
from queue import Queue
from threading import Event, Thread
from time import monotonic, sleep

from django.db import DatabaseError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase

from catalog.services.category_transfer import (
    lock_category_transfer_endpoints,
    validate_published_leaf_category,
)
from catalog.models import (
    CatalogRole, CatalogRoleAssignment, CatalogScope, CatalogScopeType,
    Product, ProductCategoryAssignment, ProductCategoryTransfer,
    ProductCategoryTransferDecision, catalog_assignment_write, catalog_scope_write,
)
from catalog.services.revisions import create_category, create_category_revision, create_product
from catalog.test_helpers import _fixture_governance_actors, publish_revision_for_test


class CategoryTransferValidationTests(TestCase):
    def setUp(self):
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()

    def _published_category(self, name):
        category = create_category(actor=self.editor)
        revision = create_category_revision(category_id=category.pk, name=name, actor=self.editor)
        publish_revision_for_test(revision)
        category.refresh_from_db()
        return category, revision


    def test_product_creation_records_exactly_one_initial_category_assignment(self):
        category = create_category(actor=self.editor)
        product = create_product(category_id=category.pk, actor=self.editor)

        history = ProductCategoryAssignment.objects.get(product=product)
        self.assertEqual(history.assignment_type, ProductCategoryAssignment.Kind.INITIAL)
        self.assertEqual(history.category_id, category.pk)
        self.assertIsNone(history.previous_category_id)
        self.assertEqual(history.assigned_by_id, self.editor.pk)
        self.assertEqual(ProductCategoryAssignment.objects.filter(product=product).count(), 1)

    def test_initial_category_assignment_history_is_append_only(self):
        category = create_category(actor=self.editor)
        product = Product.objects.create(category=category, created_by=self.editor)
        history = ProductCategoryAssignment.objects.get(product=product)
        history.category = category
        with self.assertRaises(ValidationError):
            history.save()
        with self.assertRaises(ValidationError):
            history.delete()


    def _transfer_fixture(self):
        source = create_category(actor=self.editor)
        target, _ = self._published_category("دسته مقصد انتقال")
        product = create_product(category_id=source.pk, actor=self.editor)
        with catalog_scope_write():
            source_scope = CatalogScope.objects.create(
                scope_type=CatalogScopeType.CATEGORY, category=source
            )
            target_scope = CatalogScope.objects.create(
                scope_type=CatalogScopeType.CATEGORY, category=target
            )
        with catalog_assignment_write():
            source_admin = CatalogRoleAssignment.objects.create(
                user=self.reviewer, role=CatalogRole.ADMIN, scope=source_scope
            )
            target_admin = CatalogRoleAssignment.objects.create(
                user=self.publisher, role=CatalogRole.ADMIN, scope=target_scope
            )
        transfer = ProductCategoryTransfer.objects.create(
            product=product, source_category=source, target_category=target,
            submitted_by=self.editor, reason="اصلاح دسته‌بندی مرجع",
        )
        return transfer, source_admin, source_scope, target_admin, target_scope

    def test_two_exact_side_admin_approvals_are_required_and_distinct(self):
        transfer, source_admin, source_scope, target_admin, target_scope = self._transfer_fixture()
        ProductCategoryTransferDecision.objects.create(
            transfer=transfer, side="SOURCE", decision="APPROVE",
            reviewer=self.reviewer, authority_assignment=source_admin,
            authority_scope=source_scope,
        )
        transfer.refresh_from_db()
        self.assertEqual(transfer.status, ProductCategoryTransfer.Status.SUBMITTED)

        ProductCategoryTransferDecision.objects.create(
            transfer=transfer, side="TARGET", decision="APPROVE",
            reviewer=self.publisher, authority_assignment=target_admin,
            authority_scope=target_scope,
        )
        transfer.refresh_from_db()
        self.assertEqual(transfer.status, ProductCategoryTransfer.Status.APPROVED)
        self.assertEqual(transfer.decisions.count(), 2)
        self.assertEqual(transfer.product.category_id, transfer.source_category_id)


    def test_database_rejects_transfer_to_a_current_non_leaf_category(self):
        source = create_category(actor=self.editor)
        target, target_revision = self._published_category("والد غیر برگ")
        child = create_category(actor=self.editor)
        child_revision = create_category_revision(
            category_id=child.pk, name="فرزند جاری",
            parent_revision_id=target_revision.pk, actor=self.editor,
        )
        publish_revision_for_test(child_revision)
        product = create_product(category_id=source.pk, actor=self.editor)

        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductCategoryTransfer.objects.create(
                product=product, source_category=source, target_category=target,
                submitted_by=self.editor, reason="مقصد دارای فرزند جاری",
            )

    def test_global_admin_assignment_cannot_replace_exact_category_authority(self):
        transfer, _, _, _, _ = self._transfer_fixture()
        global_scope = CatalogScope.objects.get(scope_type=CatalogScopeType.GLOBAL)
        global_admin = CatalogRoleAssignment.objects.get(
            user=self.publisher, role=CatalogRole.ADMIN, scope=global_scope
        )
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductCategoryTransferDecision.objects.create(
                transfer=transfer, side="SOURCE", decision="APPROVE",
                reviewer=self.publisher, authority_assignment=global_admin,
                authority_scope=global_scope,
            )

    def test_submitter_cannot_approve_own_transfer(self):
        transfer, source_admin, source_scope, _, _ = self._transfer_fixture()
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductCategoryTransferDecision.objects.create(
                transfer=transfer, side="SOURCE", decision="APPROVE",
                reviewer=self.editor, authority_assignment=source_admin,
                authority_scope=source_scope,
            )

    def test_target_must_have_its_own_current_published_revision(self):
        category = create_category(actor=self.editor)
        with self.assertRaises(ValidationError):
            validate_published_leaf_category(category_id=category.pk)

    def test_published_leaf_is_eligible(self):
        category, _ = self._published_category("دسته مقصد")
        self.assertEqual(validate_published_leaf_category(category_id=category.pk).pk, category.pk)

    def test_current_child_pinned_to_older_parent_revision_blocks_transfer(self):
        parent, first_parent_revision = self._published_category("والد نسخه اول")
        child = create_category(actor=self.editor)
        child_revision = create_category_revision(
            category_id=child.pk,
            name="فرزند با ارجاع تاریخی به والد",
            parent_revision_id=first_parent_revision.pk,
            actor=self.editor,
        )
        publish_revision_for_test(child_revision)
        newer_parent_revision = create_category_revision(
            category_id=parent.pk, name="والد نسخه دوم", actor=self.editor
        )
        publish_revision_for_test(newer_parent_revision)
        parent.refresh_from_db()
        self.assertEqual(parent.current_published_revision_id, newer_parent_revision.pk)
        with self.assertRaises(ValidationError):
            validate_published_leaf_category(category_id=parent.pk)

    def test_draft_child_does_not_make_target_non_leaf(self):
        parent, parent_revision = self._published_category("والد منتشرشده")
        child = create_category(actor=self.editor)
        create_category_revision(
            category_id=child.pk,
            name="فرزند پیش‌نویس",
            parent_revision_id=parent_revision.pk,
            actor=self.editor,
        )
        self.assertEqual(validate_published_leaf_category(category_id=parent.pk).pk, parent.pk)

    def test_transfer_endpoint_locks_are_sorted_and_require_both_identities(self):
        source, _ = self._published_category("مبدأ")
        target, _ = self._published_category("مقصد")
        locked = lock_category_transfer_endpoints(source_category_id=source.pk, target_category_id=target.pk)
        self.assertEqual(set(locked), {source.pk, target.pk})
        self.assertEqual(list(locked), sorted((source.pk, target.pk)))
        with self.assertRaises(ValidationError):
            lock_category_transfer_endpoints(source_category_id=source.pk, target_category_id=source.pk)
        with self.assertRaises(ValidationError):
            lock_category_transfer_endpoints(source_category_id=source.pk, target_category_id=999999999)


    def test_revoked_first_approval_authority_blocks_second_approval(self):
        transfer, source_admin, source_scope, target_admin, target_scope = self._transfer_fixture()
        ProductCategoryTransferDecision.objects.create(
            transfer=transfer, side="SOURCE", decision="APPROVE",
            reviewer=self.reviewer, authority_assignment=source_admin,
            authority_scope=source_scope,
        )

        with catalog_assignment_write():
            source_admin.revoke(actor=self.editor)

        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductCategoryTransferDecision.objects.create(
                transfer=transfer, side="TARGET", decision="APPROVE",
                reviewer=self.publisher, authority_assignment=target_admin,
                authority_scope=target_scope,
            )

        transfer.refresh_from_db()
        self.assertEqual(transfer.status, ProductCategoryTransfer.Status.SUBMITTED)
        self.assertEqual(transfer.decisions.count(), 1)


    def test_revoked_submitter_authority_blocks_transfer_submission(self):
        source = create_category(actor=self.editor)
        target, _ = self._published_category("دسته مقصد انتقال")
        product = create_product(category_id=source.pk, actor=self.editor)
        global_scope = CatalogScope.objects.get(scope_type=CatalogScopeType.GLOBAL)
        editor_assignment = CatalogRoleAssignment.objects.get(
            user=self.editor, role=CatalogRole.EDITOR, scope=global_scope
        )

        with catalog_assignment_write():
            editor_assignment.revoke(actor=self.publisher)

        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductCategoryTransfer.objects.create(
                product=product, source_category=source, target_category=target,
                submitted_by=self.editor, reason="ارسال پس از لغو دسترسی",
            )

        self.assertFalse(ProductCategoryTransfer.objects.filter(product=product).exists())


class CategoryTransferAssignmentTriggerLockOrderTests(TransactionTestCase):
    def setUp(self):
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        source = create_category(actor=self.editor)
        target = create_category(actor=self.editor)
        target_revision = create_category_revision(
            category_id=target.pk, name="Published transfer target", actor=self.editor,
        )
        publish_revision_for_test(target_revision)
        target.refresh_from_db()
        self.product = create_product(category_id=source.pk, actor=self.editor)

        with transaction.atomic():
            with catalog_scope_write():
                source_scope = CatalogScope.objects.create(
                    scope_type=CatalogScopeType.CATEGORY, category=source,
                )
                target_scope = CatalogScope.objects.create(
                    scope_type=CatalogScopeType.CATEGORY, category=target,
                )
            with catalog_assignment_write():
                source_admin = CatalogRoleAssignment.objects.create(
                    user=self.reviewer, role=CatalogRole.ADMIN, scope=source_scope,
                )
                target_admin = CatalogRoleAssignment.objects.create(
                    user=self.publisher, role=CatalogRole.ADMIN, scope=target_scope,
                )

        self.transfer = ProductCategoryTransfer.objects.create(
            product=self.product,
            source_category=source,
            target_category=target,
            submitted_by=self.editor,
            reason="Transfer trigger lock-order proof",
        )
        ProductCategoryTransferDecision.objects.create(
            transfer=self.transfer, side="SOURCE", decision="APPROVE",
            reviewer=self.reviewer, authority_assignment=source_admin,
            authority_scope=source_scope,
        )
        ProductCategoryTransferDecision.objects.create(
            transfer=self.transfer, side="TARGET", decision="APPROVE",
            reviewer=self.publisher, authority_assignment=target_admin,
            authority_scope=target_scope,
        )
        self.transfer.refresh_from_db()
        self.assertEqual(self.transfer.status, ProductCategoryTransfer.Status.APPROVED)
        self.source = source
        self.target = target

    def test_transfer_assignment_trigger_waits_for_product_before_locking_transfer(self):
        product_locked = Event()
        transfer_locked = Event()
        release_first = Event()
        second_started = Event()
        t2_pid = Queue()
        second_startup = Queue()
        t1_command = Queue()
        outcomes = Queue()

        def product_then_transfer_worker():
            close_old_connections()
            try:
                with transaction.atomic():
                    Product.objects.select_for_update().get(pk=self.product.pk)
                    product_locked.set()
                    command = t1_command.get(timeout=15)
                    if command == "ABORT":
                        raise RuntimeError("test aborted first worker to avoid reproducing the old inversion")
                    ProductCategoryTransfer.objects.select_for_update().get(pk=self.transfer.pk)
                    transfer_locked.set()
                    if not release_first.wait(timeout=15):
                        raise TimeoutError("Timed out releasing Product/Transfer locks")
                outcomes.put(("first", None))
            except BaseException as exc:
                outcomes.put(("first", exc))
            finally:
                close_old_connections()

        def assignment_insert_worker():
            close_old_connections()
            second_started.set()
            try:
                with transaction.atomic():
                    with connections["default"].cursor() as cursor:
                        cursor.execute("SELECT pg_backend_pid()")
                        t2_pid.put(cursor.fetchone()[0])
                    ProductCategoryAssignment.objects.create(
                        assignment_type=ProductCategoryAssignment.Kind.TRANSFER,
                        product=self.product,
                        category=self.target,
                        previous_category=self.source,
                        transfer=self.transfer,
                        assigned_by=self.editor,
                    )
                outcomes.put(("second", None))
            except BaseException as exc:
                second_startup.put(exc)
                outcomes.put(("second", exc))
            finally:
                close_old_connections()

        first = Thread(target=product_then_transfer_worker, daemon=True)
        second = Thread(target=assignment_insert_worker, daemon=True)
        first.start()
        self.assertTrue(product_locked.wait(timeout=10), "First worker did not lock Product")
        second.start()

        try:
            self.assertTrue(second_started.wait(timeout=10), "Assignment worker did not start")
            try:
                pid = t2_pid.get(timeout=10)
            except Exception:
                startup_error = second_startup.get_nowait() if not second_startup.empty() else None
                self.fail(f"Assignment worker could not open its PostgreSQL connection: {startup_error!r}")
            deadline = monotonic() + 10
            waiting = False
            while monotonic() < deadline:
                with connections["default"].cursor() as cursor:
                    cursor.execute(
                        "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                        [pid],
                    )
                    row = cursor.fetchone()
                if row and row[0] == "Lock":
                    waiting = True
                    break
                sleep(0.05)
            self.assertTrue(waiting, "Assignment trigger did not wait on the held Product lock")

            # A correct trigger discovers Transfer, then locks Category -> Product
            # before it requests a row lock on Transfer. The previous trigger took
            # RowShareLock on Transfer first, creating Transfer -> Product.
            with connections["default"].cursor() as cursor:
                cursor.execute(
                    """
                    SELECT EXISTS (
                        SELECT 1 FROM pg_locks
                         WHERE pid = %s
                           AND relation = 'catalog_productcategorytransfer'::regclass
                           AND mode = 'RowShareLock'
                           AND granted
                    )
                    """,
                    [pid],
                )
                transfer_locked_early = cursor.fetchone()[0]

            if transfer_locked_early:
                t1_command.put("ABORT")
                first.join(timeout=10)
                second.join(timeout=10)
                self.fail(
                    "Assignment trigger locked ProductCategoryTransfer before waiting for Product"
                )

            t1_command.put("LOCK_TRANSFER")
            self.assertTrue(
                transfer_locked.wait(timeout=10),
                "First worker could not acquire Transfer after Product",
            )
            release_first.set()
            first.join(timeout=10)
            second.join(timeout=10)
            self.assertFalse(first.is_alive(), "First worker did not terminate")
            self.assertFalse(second.is_alive(), "Assignment worker did not terminate")

            results = [outcomes.get_nowait(), outcomes.get_nowait()]
            errors = [exc for _, exc in results if exc is not None]
            self.assertEqual(errors, [])
            self.assertTrue(
                ProductCategoryAssignment.objects.filter(
                    transfer=self.transfer,
                    assignment_type=ProductCategoryAssignment.Kind.TRANSFER,
                ).exists()
            )
        finally:
            release_first.set()
            if first.is_alive():
                try:
                    t1_command.put_nowait("ABORT")
                except Exception:
                    pass
            first.join(timeout=10)
            second.join(timeout=10)
