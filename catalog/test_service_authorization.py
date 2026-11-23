from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from catalog.models import (
    CatalogRole,
    CatalogRoleAssignment,
    CatalogScope,
    CatalogScopeType,
    Category,
    CategoryRevision,
    PackageType,
    Product,
    ProductRevision,
    ProductModel,
    ProductVariant,
    catalog_assignment_write,
    catalog_scope_write,
)
from decimal import Decimal

from catalog.services.authorization import require_catalog_permission, has_catalog_permission
from catalog.services.revisions import create_category, create_category_revision, create_product, create_product_revision
from catalog.services.variant_packages import create_variant_package
from catalog.test_helpers import ensure_test_catalog_permissions, publish_revisions_for_test


class CatalogServiceAuthorizationTests(TestCase):
    def setUp(self):
        ensure_test_catalog_permissions()
        User = get_user_model()
        self.editor = User.objects.create_user("09140000001", password="test-only")
        self.no_role = User.objects.create_user("09140000002", password="test-only")

        with catalog_scope_write():
            self.scope_a = CatalogScope.objects.create(
                scope_type=CatalogScopeType.CATEGORY,
                category=Category.objects.create(),
            )
            self.scope_b = CatalogScope.objects.create(
                scope_type=CatalogScopeType.CATEGORY,
                category=Category.objects.create(),
            )
        with catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=self.editor,
                role=CatalogRole.EDITOR,
                scope=self.scope_a,
            )

    def test_actor_is_required_for_catalog_identity_creation(self):
        with self.assertRaises(PermissionDenied):
            create_category(actor=self.no_role)

        with self.assertRaises(PermissionDenied):
            create_category()


    def test_product_identity_category_is_authoritative_before_first_publication(self):
        product = create_product(category_id=self.scope_a.category_id, actor=self.editor)
        self.assertEqual(product.category_id, self.scope_a.category_id)
        self.assertIsNone(product.current_published_revision_id)
        self.assertTrue(has_catalog_permission(self.editor, "catalog.edit_draft", obj=product))


    def test_product_family_draft_identities_inherit_product_category_scope(self):
        from measurement.models import SaleUnit

        product = create_product(category_id=self.scope_a.category_id, actor=self.editor)
        model = ProductModel.objects.create(product=product)
        variant = ProductVariant.objects.create(
            product=product,
            sale_unit=SaleUnit.objects.get(measurement_unit__code="ea"),
        )

        self.assertTrue(has_catalog_permission(self.editor, "catalog.edit_draft", obj=model))
        self.assertTrue(has_catalog_permission(self.editor, "catalog.edit_draft", obj=variant))

    def test_product_category_is_required_in_model_and_database(self):
        from django.db import IntegrityError, transaction

        self.assertFalse(Product._meta.get_field("category").null)
        invalid = Product(category=None)
        with self.assertRaises(ValidationError):
            invalid.full_clean()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Product.objects.create(category=None)

    def test_model_save_cannot_reclassify_product(self):
        product = create_product(category_id=self.scope_a.category_id, actor=self.editor)
        product.category = self.scope_b.category
        with self.assertRaises(ValidationError):
            product.save()

    def test_product_revision_cannot_reclassify_its_product(self):
        product = create_product(category_id=self.scope_a.category_id, actor=self.editor)
        foreign_revision = CategoryRevision.objects.create(
            category_id=self.scope_b.category_id,
            revision_number=1,
            name="دسته خارج از دامنه محصول",
        )
        with self.assertRaises(ValidationError):
            create_product_revision(
                product_id=product.pk,
                category_revision_id=foreign_revision.pk,
                name="محصول با دسته نامعتبر",
                actor=self.editor,
            )

        from django.db import DatabaseError, transaction
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                ProductRevision.objects.create(
                    product=product,
                    category_revision=foreign_revision,
                    revision_number=1,
                    name="درج مستقیم نسخه با دسته نامعتبر",
                )

    def test_product_category_cannot_be_changed_outside_transfer_workflow(self):
        from django.db import DatabaseError, connection, transaction
        if connection.vendor != "postgresql":
            self.skipTest("The immutable identity-category guard requires PostgreSQL.")
        product = create_product(category_id=self.scope_a.category_id, actor=self.editor)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                Product.objects.filter(pk=product.pk).update(category_id=self.scope_b.category_id)

    def test_variant_package_revision_inherits_parent_variant_category_scope(self):
        from catalog.models import Product, ProductRevision, ProductVariant, ProductVariantRevision, VariantPackage, VariantPackageRevision
        from measurement.models import SaleUnit

        category_revision = CategoryRevision.objects.create(
            category_id=self.scope_b.category_id,
            revision_number=1,
            name="دسته دوم",
        )
        product = Product.objects.create(category=self.scope_b.category)
        product_revision = ProductRevision.objects.create(
            product=product,
            category_revision=category_revision,
            revision_number=1,
            name="محصول دوم",
        )
        sale_unit = SaleUnit.objects.get(measurement_unit__code="kg")
        variant = ProductVariant.objects.create(product=product, sale_unit=sale_unit)
        variant_revision = ProductVariantRevision.objects.create(
            product_variant=variant,
            product_revision=product_revision,
            sale_unit=sale_unit,
            revision_number=1,
            minimum_quantity=Decimal("1"),
            sale_increment=Decimal("1"),
        )

        publish_revisions_for_test(
            [category_revision, product_revision, variant_revision]
        )
        variant.refresh_from_db()

        with catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=self.editor,
                role=CatalogRole.EDITOR,
                scope=self.scope_b,
            )
        package = create_variant_package(product_variant_id=variant.pk, actor=self.editor)

        User = get_user_model()
        other_editor = User.objects.create_user("09140000003", password="test-only")
        with catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=other_editor,
                role=CatalogRole.EDITOR,
                scope=self.scope_a,
            )
        with self.assertRaises(PermissionDenied):
            create_variant_package(product_variant_id=variant.pk, actor=other_editor)

        package_type = PackageType.objects.create(code="test-box", name="بسته آزمایشی")
        package_revision = VariantPackageRevision.objects.create(
            variant_package=package,
            package_type=package_type,
            product_variant_revision=variant_revision,
            revision_number=1,
            name="بسته",
            packaging_level="CONSUMER_UNIT",
            quantity=Decimal("1"),
        )

        with self.assertRaises(PermissionDenied):
            require_catalog_permission(
                other_editor, "catalog.edit_draft", obj=package_revision
            )


    def test_category_editor_is_limited_to_assigned_category_scope(self):
        allowed = create_category_revision(
            category_id=self.scope_a.category_id,
            name="دسته مجاز",
            actor=self.editor,
        )
        self.assertEqual(allowed.category_id, self.scope_a.category_id)

        with self.assertRaises(PermissionDenied):
            create_category_revision(
                category_id=self.scope_b.category_id,
                name="دسته غیرمجاز",
                actor=self.editor,
            )
