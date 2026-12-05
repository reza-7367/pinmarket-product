from decimal import Decimal

from catalog.test_helpers import _fixture_governance_actors, publish_revision_for_test

from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.test import TestCase

from catalog.models import (
    AttributeDefinition,
    AttributeDefinitionRevision,
    Category,
    CategoryRevision,
    Product,
    ProductRevision,
    ProductVariant,
    ProductVariantRevision,
)
from catalog.services import create_attribute_definition_revision, create_product_variant_revision
from measurement.models import MeasurementUnit
from catalog.models import SaleUnit
from measurement.services import create_measurement_unit_revision, publish_measurement_unit_revision


class CatalogMeasurementRevisionPinTests(TestCase):
    def setUp(self):
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        category = Category.objects.create()
        category_revision = CategoryRevision.objects.create(
            category=category,
            revision_number=1,
            name="دسته آزمایشی",
        )
        publish_revision_for_test(category_revision)
        product = Product.objects.create(category=category)
        self.product_revision = ProductRevision.objects.create(
            product=product,
            category_revision=category_revision,
            revision_number=1,
            name="محصول آزمایشی",
        )
        self.gram_unit = MeasurementUnit.objects.get(code="g")
        self.kilogram_unit = MeasurementUnit.objects.get(code="kg")
        self.sale_unit = SaleUnit.objects.get(measurement_unit=self.gram_unit)
        self.variant = ProductVariant.objects.create(product=product, sale_unit=self.sale_unit)


    def test_sale_unit_is_unique_per_measurement_unit(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            SaleUnit.objects.create(measurement_unit=self.gram_unit)

    def test_sale_unit_measurement_identity_is_immutable_at_model_layer(self):
        unused_unit = MeasurementUnit.objects.create(
            dimension=self.gram_unit.dimension,
            code="mg-model",
            is_active=False,
        )
        self.sale_unit.measurement_unit = unused_unit
        with self.assertRaises(ValidationError):
            self.sale_unit.save()

    def test_database_rejects_sale_unit_measurement_identity_update(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL trigger behavior is required.")
        unused_unit = MeasurementUnit.objects.create(
            dimension=self.gram_unit.dimension,
            code="mg-db-guard",
            is_active=False,
        )
        with self.assertRaises(DatabaseError), transaction.atomic():
            SaleUnit.objects.filter(pk=self.sale_unit.pk).update(
                measurement_unit=unused_unit
            )

    def test_variant_and_attribute_revisions_pin_exact_measurement_revision(self):
        first_measurement_revision = self.gram_unit.current_published_revision
        variant_revision = create_product_variant_revision(actor=self.editor, 
            product_variant_id=self.variant.pk,
            product_revision_id=self.product_revision.pk,
            minimum_quantity="1",
            sale_increment="1",
        )
        definition = AttributeDefinition.objects.create(
            code="net-weight",
            scope="VARIANT",
            data_type="DECIMAL",
        )
        attribute_revision = create_attribute_definition_revision(actor=self.editor, 
            attribute_definition_id=definition.pk,
            label="وزن خالص",
            unit_id=self.gram_unit.pk,
        )
        self.assertEqual(variant_revision.sale_unit_revision_id, first_measurement_revision.pk)
        self.assertEqual(attribute_revision.unit_revision_id, first_measurement_revision.pk)
        self.assertEqual(variant_revision.sale_unit_revision_source, "EXPLICIT")
        self.assertEqual(attribute_revision.unit_revision_source, "EXPLICIT")

        draft = create_measurement_unit_revision(
            measurement_unit_id=self.gram_unit.pk,
            name="گرم اصلاح‌شده",
            symbol="g",
            to_base_factor=Decimal("0.002"),
        )
        second_measurement_revision = publish_measurement_unit_revision(revision_id=draft.pk)

        variant_revision_2 = create_product_variant_revision(actor=self.editor, 
            product_variant_id=self.variant.pk,
            product_revision_id=self.product_revision.pk,
            minimum_quantity="1",
            sale_increment="1",
        )
        attribute_revision_2 = create_attribute_definition_revision(actor=self.editor, 
            attribute_definition_id=definition.pk,
            label="وزن خالص",
            unit_id=self.gram_unit.pk,
        )

        self.assertEqual(variant_revision.sale_unit_revision_id, first_measurement_revision.pk)
        self.assertEqual(attribute_revision.unit_revision_id, first_measurement_revision.pk)
        self.assertEqual(variant_revision_2.sale_unit_revision_id, second_measurement_revision.pk)
        self.assertEqual(attribute_revision_2.unit_revision_id, second_measurement_revision.pk)

    def test_database_rejects_variant_pin_to_another_units_revision(self):
        gram_revision = self.gram_unit.current_published_revision
        kilogram_sale_unit = SaleUnit.objects.get(measurement_unit=self.kilogram_unit)
        other_variant = ProductVariant.objects.create(
            product=self.variant.product,
            sale_unit=kilogram_sale_unit,
        )
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductVariantRevision.objects.create(
                product_variant=other_variant,
                product_revision=self.product_revision,
                sale_unit=kilogram_sale_unit,
                sale_unit_revision=gram_revision,
                revision_number=1,
                minimum_quantity=Decimal("1"),
                sale_increment=Decimal("1"),
            )

    def test_database_rejects_attribute_pin_to_another_units_revision(self):
        definition = AttributeDefinition.objects.create(
            code="volume",
            scope="VARIANT",
            data_type="DECIMAL",
        )
        with self.assertRaises(DatabaseError), transaction.atomic():
            AttributeDefinitionRevision.objects.create(
                attribute_definition=definition,
                revision_number=1,
                label="حجم",
                unit=self.gram_unit,
                unit_revision=self.kilogram_unit.current_published_revision,
                unit_revision_source="EXPLICIT",
            )

    def test_database_rejects_new_variant_revision_pinned_to_stale_unit_revision(self):
        old_revision = self.gram_unit.current_published_revision
        draft = create_measurement_unit_revision(
            measurement_unit_id=self.gram_unit.pk,
            name="گرم جدید",
            symbol="g",
            to_base_factor=Decimal("0.003"),
        )
        publish_measurement_unit_revision(revision_id=draft.pk)
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductVariantRevision.objects.create(
                product_variant=self.variant,
                product_revision=self.product_revision,
                sale_unit=self.sale_unit,
                sale_unit_revision=old_revision,
                sale_unit_revision_source="EXPLICIT",
                revision_number=1,
                minimum_quantity=Decimal("1"),
                sale_increment=Decimal("1"),
            )

    def test_database_rejects_new_variant_revision_for_inactive_sale_unit(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL trigger behavior is required.")
        self.sale_unit.is_active = False
        self.sale_unit.save(update_fields=("is_active",))
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductVariantRevision.objects.create(
                product_variant=self.variant,
                product_revision=self.product_revision,
                sale_unit=self.sale_unit,
                sale_unit_revision=self.gram_unit.current_published_revision,
                sale_unit_revision_source="EXPLICIT",
                revision_number=1,
                minimum_quantity=Decimal("1"),
                sale_increment=Decimal("1"),
            )

    def test_database_rejects_new_variant_revision_for_inactive_measurement_unit(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL trigger behavior is required.")
        from measurement.services import deactivate_measurement_unit

        deactivate_measurement_unit(measurement_unit_id=self.gram_unit.pk)
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductVariantRevision.objects.create(
                product_variant=self.variant,
                product_revision=self.product_revision,
                sale_unit=self.sale_unit,
                sale_unit_revision=self.gram_unit.current_published_revision,
                sale_unit_revision_source="EXPLICIT",
                revision_number=1,
                minimum_quantity=Decimal("1"),
                sale_increment=Decimal("1"),
            )

    def test_non_decimal_attribute_cannot_pin_a_measurement_unit(self):
        definition = AttributeDefinition.objects.create(
            code="manufacturer-name",
            scope="VARIANT",
            data_type="TEXT",
        )
        with self.assertRaises(ValidationError):
            create_attribute_definition_revision(actor=self.editor, 
                attribute_definition_id=definition.pk,
                label="نام سازنده",
                unit_id=self.gram_unit.pk,
            )
