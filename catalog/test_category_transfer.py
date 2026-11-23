from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.db import DatabaseError, transaction
from django.test import TestCase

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
