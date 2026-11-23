from unittest.mock import patch
from catalog.test_helpers import publish_revision_for_test as publish_fixture_revision, publish_revisions_for_test, _fixture_governance_actors
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.test import TestCase

from catalog.models import (
    Category, CategoryRevision, Product, ProductRevision, ProductVariant,
    ProductVariantRevision, VariantPackage, VariantPackageRevision)
from catalog.services import (
    create_package_type, create_variant_package, create_variant_package_revision)
from measurement.models import SaleUnit


class VariantPackageTests(TestCase):
    def setUp(self):
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        category = Category.objects.create()
        category_revision = CategoryRevision.objects.create(
            category=category, revision_number=1, name="عمومی")
        publish_fixture_revision(category_revision)
        product = Product.objects.create(category=category)
        product_revision = ProductRevision.objects.create(
            product=product, category_revision=category_revision,
            revision_number=1, name="محصول آزمایشی")
        sale_unit = SaleUnit.objects.get(measurement_unit__code="kg")
        self.variant = ProductVariant.objects.create(product=product, sale_unit=sale_unit)
        self.variant_revision = ProductVariantRevision.objects.create(
            product_variant=self.variant, product_revision=product_revision,
            sale_unit=sale_unit, revision_number=1, name="گونه یک کیلوگرمی",
            minimum_quantity=Decimal("0.5"), maximum_quantity=Decimal("20"),
            sale_increment=Decimal("0.5"))
        publish_revisions_for_test([product_revision, self.variant_revision])
        self.package_type = create_package_type(code="bottle", name="بطری", actor=self.editor)

    def test_package_creation_authorizes_after_identity_chain_lock(self):
        events = []
        from catalog.services import variant_packages as package_service
        original_permission = package_service.require_catalog_permission
        original_identity_lock = package_service.require_effectively_active

        def observe_permission(*args, **kwargs):
            events.append(("permission", kwargs.get("lock", True)))
            return original_permission(*args, **kwargs)

        def observe_identity_lock(*args, **kwargs):
            events.append(("identity_chain", kwargs.get("lock", False)))
            return original_identity_lock(*args, **kwargs)

        with (
            patch("catalog.services.variant_packages.require_catalog_permission", side_effect=observe_permission),
            patch("catalog.services.variant_packages.require_effectively_active", side_effect=observe_identity_lock),
        ):
            create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)

        self.assertEqual(
            events,
            [("permission", False), ("identity_chain", True), ("permission", True)],
        )

    def test_package_revision_locks_identity_and_package_before_permission(self):
        package = create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)
        events = []
        from catalog.services import variant_packages as package_service
        original_identity_lock = package_service.require_effectively_active
        original_package_lock = VariantPackage.objects.select_for_update
        original_permission = package_service.require_catalog_permission

        def reject_pinned_revision_row_lock(*args, **kwargs):
            raise AssertionError("The immutable published ProductVariantRevision must not be row-locked.")

        def observe_identity_lock(*args, **kwargs):
            events.append("identity_chain")
            return original_identity_lock(*args, **kwargs)

        def observe_package_lock(*args, **kwargs):
            events.append("variant_package")
            return original_package_lock(*args, **kwargs)

        def observe_permission(*args, **kwargs):
            events.append("permission")
            return original_permission(*args, **kwargs)

        with (
            patch.object(
                ProductVariantRevision.objects,
                "select_for_update",
                side_effect=reject_pinned_revision_row_lock,
            ),
            patch("catalog.services.variant_packages.require_effectively_active", side_effect=observe_identity_lock),
            patch.object(VariantPackage.objects, "select_for_update", side_effect=observe_package_lock),
            patch("catalog.services.variant_packages.require_catalog_permission", side_effect=observe_permission),
        ):
            create_variant_package_revision(
                variant_package_id=package.pk,
                product_variant_revision_id=self.variant_revision.pk,
                package_type_id=self.package_type.pk,
                name="بسته با ترتیب قفل",
                packaging_level="CASE",
                quantity="1",
                actor=self.editor,
            )

        self.assertEqual(events, ["identity_chain", "variant_package", "permission"])

    def test_revision_pins_exact_variant_revision_and_publishes_pointer(self):
        package = create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)
        revision = create_variant_package_revision(
            variant_package_id=package.pk, product_variant_revision_id=self.variant_revision.pk,
            package_type_id=self.package_type.pk, name="بطری نیم لیتری",
            packaging_level="CONSUMER_UNIT", quantity="0.5", actor=self.editor)
        self.assertEqual(revision.quantity, Decimal("0.500000"))
        self.assertEqual(revision.product_variant_revision_id, self.variant_revision.pk)
        publish_fixture_revision(revision)
        package.refresh_from_db()
        revision.refresh_from_db()
        self.assertEqual(package.current_published_revision_id, revision.pk)
        self.assertEqual(revision.status, "PUBLISHED")

    def test_revision_sequence_is_independent_and_monotonic(self):
        package = create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)
        first = create_variant_package_revision(
            variant_package_id=package.pk, product_variant_revision_id=self.variant_revision.pk,
            package_type_id=self.package_type.pk, name="نیم کیلو",
            packaging_level="CONSUMER_UNIT", quantity="0.5", actor=self.editor)
        second = create_variant_package_revision(
            variant_package_id=package.pk, product_variant_revision_id=self.variant_revision.pk,
            package_type_id=self.package_type.pk, name="یک کیلو",
            packaging_level="CASE", quantity="1", actor=self.editor)
        self.assertEqual((first.revision_number, second.revision_number), (1, 2))

    def test_service_rejects_variant_revision_from_another_variant(self):
        other = ProductVariant.objects.create(product=self.variant.product, sale_unit=self.variant.sale_unit)
        other_revision = ProductVariantRevision.objects.create(
            product_variant=other, product_revision=self.variant_revision.product_revision,
            sale_unit=other.sale_unit, revision_number=1,
            minimum_quantity=Decimal("1"), sale_increment=Decimal("1"))
        publish_fixture_revision(other_revision)
        package = create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)
        with self.assertRaises(ValidationError):
            create_variant_package_revision(
                variant_package_id=package.pk, product_variant_revision_id=other_revision.pk,
                package_type_id=self.package_type.pk, name="نامعتبر",
                packaging_level="CASE", quantity="1", actor=self.editor)

    def test_database_rejects_cross_variant_pin(self):
        other = ProductVariant.objects.create(product=self.variant.product, sale_unit=self.variant.sale_unit)
        other_revision = ProductVariantRevision.objects.create(
            product_variant=other, product_revision=self.variant_revision.product_revision,
            sale_unit=other.sale_unit, revision_number=1,
            minimum_quantity=Decimal("1"), sale_increment=Decimal("1"))
        publish_fixture_revision(other_revision)
        package = create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)
        with self.assertRaises(DatabaseError), transaction.atomic():
            VariantPackageRevision.objects.create(
                variant_package=package, product_variant_revision=other_revision,
                package_type=self.package_type, revision_number=1, name="نامعتبر",
                packaging_level="CASE", quantity=Decimal("1"))

    def test_quantity_rejects_float_zero_negative_and_excess_precision(self):
        package = create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)
        for invalid in (0.5, "0", "-1", "0.0000001"):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                create_variant_package_revision(
                    variant_package_id=package.pk, product_variant_revision_id=self.variant_revision.pk,
                    package_type_id=self.package_type.pk, name="بسته",
                    packaging_level="CASE", quantity=invalid, actor=self.editor)

    def test_inactive_type_cannot_be_used_for_new_package_revisions(self):
        package = create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)
        draft = create_variant_package_revision(
            variant_package_id=package.pk, product_variant_revision_id=self.variant_revision.pk,
            package_type_id=self.package_type.pk, name="بسته",
            packaging_level="CASE", quantity="1", actor=self.editor)
        self.package_type.is_active = False
        self.package_type.save(update_fields=("is_active",))
        # PublicationGroup validation rejects inactive package types; creation is
        # also fail-closed before a revision can be submitted for publication.
        with self.assertRaises(ValidationError):
            create_variant_package_revision(
                variant_package_id=package.pk, product_variant_revision_id=self.variant_revision.pk,
                package_type_id=self.package_type.pk, name="بسته دوم",
                packaging_level="CASE", quantity="2", actor=self.editor)

    def test_published_revision_is_immutable_in_python_and_database(self):
        package = create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)
        revision = create_variant_package_revision(
            variant_package_id=package.pk, product_variant_revision_id=self.variant_revision.pk,
            package_type_id=self.package_type.pk, name="بسته",
            packaging_level="CASE", quantity="1", actor=self.editor)
        publish_fixture_revision(revision)
        revision.name = "تغییر"
        with self.assertRaises(ValidationError):
            revision.save()
        with self.assertRaises(DatabaseError), transaction.atomic():
            VariantPackageRevision.objects.filter(pk=revision.pk).update(name="تغییر مستقیم")

    def test_variant_package_identity_cannot_be_reassigned(self):
        package = create_variant_package(product_variant_id=self.variant.pk, actor=self.editor)
        other = ProductVariant.objects.create(product=self.variant.product, sale_unit=self.variant.sale_unit)
        with self.assertRaises(DatabaseError), transaction.atomic():
            VariantPackage.objects.filter(pk=package.pk).update(product_variant=other)

    def test_package_type_code_is_immutable(self):
        self.package_type.code = "jar"
        with self.assertRaises(ValidationError):
            self.package_type.save()
