from catalog.test_helpers import (
    _fixture_governance_actors,
    publish_revision_for_test as publish_fixture_revision,
    publish_revisions_for_test,
    ensure_test_sale_unit,
)
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from measurement.models import SaleUnit
from .services import (
    create_attribute_choice,
    create_attribute_choice_revision,
    create_attribute_definition,
    create_attribute_definition_revision,
    create_category_attribute,
    get_effective_category_attributes,
    create_category,
    create_category_revision,
    create_product_model_revision,
    create_product_revision,
    create_product_variant,
    create_product_variant_revision)
from .models import (
    AttributeDefinition,
    AttributeDefinitionRevision,
    Category,
    CategoryRevision,
    Product,
    ProductModel,
    ProductModelRevision,
    ProductRevision,
    ProductVariant,
    ProductVariantRevision)


class CatalogIdentityTests(TestCase):
    def setUp(self):
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        self.category = Category.objects.create()
        self.category_revision = CategoryRevision.objects.create(
            category=self.category, revision_number=1, name="عمومی")
        publish_fixture_revision(self.category_revision)
        self.product = Product.objects.create(category=self.category)
        self.unit = SaleUnit.objects.get(measurement_unit__code="ea")
        self.product_revision = ProductRevision.objects.create(
            product=self.product,
            category_revision=self.category_revision,
            revision_number=1,
            name="آب معدنی")

    def publish_minimal_product(self):
        variant = ProductVariant.objects.create(product=self.product, sale_unit=self.unit)
        variant_revision = ProductVariantRevision.objects.create(
            product_variant=variant,
            product_revision=self.product_revision,
            sale_unit=self.unit,
            revision_number=1,
            minimum_quantity=Decimal("1"),
            sale_increment=Decimal("1"))
        publish_revisions_for_test([self.product_revision, variant_revision])

    def test_category_revision_tree_and_service_cycle_validation(self):
        child = create_category(actor=self.editor)
        child_revision = create_category_revision(actor=self.editor, 
            category_id=child.pk, name="نوشیدنی", parent_revision_id=self.category_revision.pk
        )
        self.assertEqual(child_revision.parent_revision_id, self.category_revision.pk)
        with self.assertRaises(ValidationError):
            create_category_revision(actor=self.editor, 
                category_id=self.category.pk, name="چرخه", parent_revision_id=child_revision.pk
            )

    def test_product_revision_pins_exact_category_revision(self):
        next_category_revision = CategoryRevision.objects.create(
            category=self.category, revision_number=2, name="عمومی جدید"
        )
        product = Product.objects.create(category=self.category)
        revision = ProductRevision.objects.create(
            product=product, category_revision=next_category_revision,
            revision_number=1, name="محصول آزمایشی"
        )
        self.assertEqual(revision.category_revision_id, next_category_revision.pk)

    def test_attribute_definition_scope_and_type_are_immutable(self):
        definition = create_attribute_definition(actor=self.editor, 
            code="screen_size", scope="VARIANT", data_type="DECIMAL"
        )
        definition.scope = "PRODUCT"
        with self.assertRaises(ValidationError):
            definition.save()
        definition.refresh_from_db()
        definition.data_type = "TEXT"
        with self.assertRaises(ValidationError):
            definition.save()
        with self.assertRaises(DatabaseError), transaction.atomic():
            AttributeDefinition.objects.filter(pk=definition.pk).update(scope="PRODUCT")

    def test_attribute_definition_rejects_unsupported_type(self):
        with self.assertRaises(ValidationError):
            create_attribute_definition(actor=self.editor, 
                code="unknown", scope="PRODUCT", data_type="JSON"
            )

    def test_attribute_revision_validates_type_specific_configuration(self):
        definition = create_attribute_definition(actor=self.editor, 
            code="weight", scope="VARIANT", data_type="DECIMAL"
        )
        with self.assertRaises(ValidationError):
            create_attribute_definition_revision(actor=self.editor, 
                attribute_definition_id=definition.pk,
                label="وزن",
                text_max_length=20)

    def test_attribute_text_pattern_must_be_valid(self):
        definition = create_attribute_definition(actor=self.editor, 
            code="model_code", scope="MODEL", data_type="TEXT"
        )
        with self.assertRaises(ValidationError):
            create_attribute_definition_revision(actor=self.editor, 
                attribute_definition_id=definition.pk,
                label="کد مدل",
                text_pattern="[")

    def test_attribute_definition_revision_publication_updates_identity_pointer(self):
        definition = create_attribute_definition(actor=self.editor, 
            code="material", scope="VARIANT", data_type="TEXT"
        )
        revision = create_attribute_definition_revision(actor=self.editor, 
            attribute_definition_id=definition.pk,
            label="جنس",
            text_min_length=2,
            text_max_length=40,
            is_filterable=True)
        publish_fixture_revision(revision)
        definition.refresh_from_db()
        revision.refresh_from_db()
        self.assertEqual(definition.current_published_revision_id, revision.pk)
        self.assertEqual(revision.status, "PUBLISHED")
        with self.assertRaises(ValidationError):
            revision.label = "نام جدید"
            revision.save()
        with self.assertRaises(DatabaseError), transaction.atomic():
            AttributeDefinitionRevision.objects.filter(pk=revision.pk).update(label="تغییر غیرمجاز")

    def test_category_publication_updates_current_revision_pointer(self):
        draft = create_category_revision(actor=self.editor, 
            category_id=self.category.pk,
            name="دسته جدید")
        published = publish_fixture_revision(draft)
        self.category.refresh_from_db()
        self.assertEqual(self.category.current_published_revision_id, published.pk)

    def test_product_model_is_optional_for_variant(self):
        variant = ProductVariant.objects.create(product=self.product, sale_unit=self.unit)
        unit = SaleUnit.objects.get(measurement_unit__code="ea")
        revision = ProductVariantRevision.objects.create(
            product_variant=variant,
            product_revision=self.product_revision,
            sale_unit=unit,
            revision_number=1,
            minimum_quantity=Decimal("1"),
            sale_increment=Decimal("1"))
        self.assertEqual(revision.product_variant.product_id, self.product.pk)
        self.assertIsNone(variant.product_model_id)

    def test_model_and_variant_have_independent_identity_and_revision_sequences(self):
        model = ProductModel.objects.create(product=self.product)
        model_revision = ProductModelRevision.objects.create(
            product_model=model,
            product_revision=self.product_revision,
            revision_number=1,
            name="مدل پایه")
        variant = ProductVariant.objects.create(product=self.product, product_model=model, sale_unit=self.unit)
        unit = SaleUnit.objects.get(measurement_unit__code="ea")
        variant_revision = ProductVariantRevision.objects.create(
            product_variant=variant,
            product_revision=self.product_revision,
            product_model_revision=model_revision,
            sale_unit=unit,
            revision_number=1,
            minimum_quantity=Decimal("1"),
            sale_increment=Decimal("1"))
        self.assertEqual(model_revision.revision_number, 1)
        self.assertEqual(variant_revision.revision_number, 1)

    def test_variant_quantity_constraints_reject_zero_increment(self):
        variant = ProductVariant.objects.create(product=self.product, sale_unit=self.unit)
        unit = SaleUnit.objects.get(measurement_unit__code="ea")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductVariantRevision.objects.create(
                product_variant=variant,
                product_revision=self.product_revision,
                sale_unit=unit,
                revision_number=1,
                minimum_quantity=Decimal("1"),
                sale_increment=Decimal("0"))

    def test_variant_maximum_cannot_be_below_minimum(self):
        variant = ProductVariant.objects.create(product=self.product, sale_unit=self.unit)
        unit = SaleUnit.objects.get(measurement_unit__code="ea")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductVariantRevision.objects.create(
                product_variant=variant,
                product_revision=self.product_revision,
                sale_unit=unit,
                revision_number=1,
                minimum_quantity=Decimal("2"),
                maximum_quantity=Decimal("1"),
                sale_increment=Decimal("1"))

    def test_revision_services_allocate_independent_monotonic_numbers(self):
        second_product_revision = create_product_revision(actor=self.editor, 
            product_id=self.product.pk,
            category_revision_id=self.category_revision.pk,
            name="آب معدنی اصلاح‌شده")
        self.assertEqual(second_product_revision.revision_number, 2)

        model = ProductModel.objects.create(product=self.product)
        model_revision_1 = create_product_model_revision(actor=self.editor, 
            product_model_id=model.pk,
            product_revision_id=self.product_revision.pk,
            name="مدل اول")
        model_revision_2 = create_product_model_revision(actor=self.editor, 
            product_model_id=model.pk,
            product_revision_id=self.product_revision.pk,
            name="مدل دوم")
        self.assertEqual((model_revision_1.revision_number, model_revision_2.revision_number), (1, 2))

        variant = create_product_variant(actor=self.editor, product_id=self.product.pk, sale_unit_id=self.unit.pk)
        variant_revision_1 = create_product_variant_revision(actor=self.editor, 
            product_variant_id=variant.pk,
            product_revision_id=self.product_revision.pk,
            minimum_quantity="0.25",
            sale_increment="0.25")
        variant_revision_2 = create_product_variant_revision(actor=self.editor, 
            product_variant_id=variant.pk,
            product_revision_id=self.product_revision.pk,
            minimum_quantity="0.50",
            sale_increment="0.25")
        self.assertEqual((variant_revision_1.revision_number, variant_revision_2.revision_number), (1, 2))

    def test_variant_revision_service_rejects_binary_float_quantities(self):
        variant = create_product_variant(actor=self.editor, product_id=self.product.pk, sale_unit_id=self.unit.pk)
        with self.assertRaises(ValidationError):
            create_product_variant_revision(actor=self.editor, 
                product_variant_id=variant.pk,
                product_revision_id=self.product_revision.pk,
                minimum_quantity=0.1,
                sale_increment="0.1")

    def test_variant_revision_service_rejects_non_multiple_minimum(self):
        variant = create_product_variant(actor=self.editor, product_id=self.product.pk, sale_unit_id=self.unit.pk)
        with self.assertRaises(ValidationError):
            create_product_variant_revision(actor=self.editor, 
                product_variant_id=variant.pk,
                product_revision_id=self.product_revision.pk,
                minimum_quantity="0.3",
                sale_increment="0.2")

    def test_published_revision_cannot_be_changed_in_place(self):
        self.publish_minimal_product()
        self.product_revision.name = "نام جدید"
        with self.assertRaises(ValidationError):
            self.product_revision.save()

    def test_published_revision_cannot_be_deleted(self):
        self.publish_minimal_product()
        with self.assertRaises(ValidationError):
            self.product_revision.delete()

    def test_published_revision_is_immutable_even_through_queryset_update(self):
        self.publish_minimal_product()
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductRevision.objects.filter(pk=self.product_revision.pk).update(name="تغییر غیرمجاز")

    def test_variant_sale_unit_cannot_be_reassigned(self):
        variant = ProductVariant.objects.create(product=self.product, sale_unit=self.unit)
        kg = SaleUnit.objects.get(measurement_unit__code="kg")
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductVariant.objects.filter(pk=variant.pk).update(sale_unit=kg)


class CatalogRelationalIntegrityTests(TestCase):
    def setUp(self):
        category = Category.objects.create()
        category_revision = CategoryRevision.objects.create(
            category=category, revision_number=1, name="عمومی")
        publish_fixture_revision(category_revision)
        self.product = Product.objects.create(category=category)
        self.other_product = Product.objects.create(category=category)
        self.product_revision = ProductRevision.objects.create(
            product=self.product, category_revision=category_revision,
            revision_number=1, name="محصول الف"
        )
        self.other_product_revision = ProductRevision.objects.create(
            product=self.other_product, category_revision=category_revision,
            revision_number=1, name="محصول ب"
        )
        self.unit = SaleUnit.objects.get(measurement_unit__code="ea")

    def test_model_revision_cannot_pin_another_products_revision(self):
        model = ProductModel.objects.create(product=self.product)
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductModelRevision.objects.create(
                product_model=model,
                product_revision=self.other_product_revision,
                revision_number=1,
                name="مدل نامعتبر")

    def test_variant_cannot_reference_model_from_another_product(self):
        model = ProductModel.objects.create(product=self.other_product)
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductVariant.objects.create(product=self.product, product_model=model, sale_unit=self.unit)

    def test_variant_revision_must_pin_matching_model_revision(self):
        model = ProductModel.objects.create(product=self.product)
        model_revision = ProductModelRevision.objects.create(
            product_model=model,
            product_revision=self.product_revision,
            revision_number=1,
            name="مدل")
        other_model = ProductModel.objects.create(product=self.other_product)
        other_model_revision = ProductModelRevision.objects.create(
            product_model=other_model,
            product_revision=self.other_product_revision,
            revision_number=1,
            name="مدل دیگر")
        variant = ProductVariant.objects.create(product=self.product, product_model=model, sale_unit=self.unit)
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductVariantRevision.objects.create(
                product_variant=variant,
                product_revision=self.product_revision,
                product_model_revision=other_model_revision,
                sale_unit=self.unit,
                revision_number=1,
                minimum_quantity=Decimal("1"),
                sale_increment=Decimal("1"))

    def test_variant_sale_unit_is_stable_across_revisions(self):
        kg = SaleUnit.objects.get(measurement_unit__code="kg")
        ea = self.unit
        variant = ProductVariant.objects.create(product=self.product, sale_unit=kg)
        ProductVariantRevision.objects.create(
            product_variant=variant,
            product_revision=self.product_revision,
            sale_unit=kg,
            revision_number=1,
            minimum_quantity=Decimal("1"),
            sale_increment=Decimal("1"))
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductVariantRevision.objects.create(
                product_variant=variant,
                product_revision=self.product_revision,
                sale_unit=ea,
                revision_number=2,
                minimum_quantity=Decimal("1"),
                sale_increment=Decimal("1"))



class CatalogPublicationConstraintTests(TransactionTestCase):
    def setUp(self):
        # TransactionTestCase flushes migration-seeded rows; rebuild the shared fixture.
        ensure_test_sale_unit()
        category = Category.objects.create()
        self.category_revision = CategoryRevision.objects.create(
            category=category, revision_number=1, name="عمومی")
        publish_fixture_revision(self.category_revision)

    def test_related_product_model_and_variant_revisions_publish_atomically(self):
        product = Product.objects.create(category=self.category_revision.category)
        product_revision = ProductRevision.objects.create(
            product=product,
            category_revision=self.category_revision,
            revision_number=1,
            name="گوشی هوشمند")
        model = ProductModel.objects.create(product=product)
        model_revision = ProductModelRevision.objects.create(
            product_model=model,
            product_revision=product_revision,
            revision_number=1,
            name="مدل پایه")
        sale_unit = SaleUnit.objects.get(measurement_unit__code="ea")
        variant = ProductVariant.objects.create(
            product=product,
            product_model=model,
            sale_unit=sale_unit)
        variant_revision = ProductVariantRevision.objects.create(
            product_variant=variant,
            product_revision=product_revision,
            product_model_revision=model_revision,
            sale_unit=sale_unit,
            sale_unit_revision=sale_unit.measurement_unit.current_published_revision,
            revision_number=1,
            minimum_quantity=Decimal("1"),
            sale_increment=Decimal("1"))

        publish_revisions_for_test([product_revision, model_revision, variant_revision])

        product.refresh_from_db()
        model.refresh_from_db()
        variant.refresh_from_db()
        self.assertEqual(product.current_published_revision_id, product_revision.pk)
        self.assertEqual(model.current_published_revision_id, model_revision.pk)
        self.assertEqual(variant.current_published_revision_id, variant_revision.pk)
    def test_product_publication_rejects_a_non_leaf_category_revision(self):
        child_category = Category.objects.create()
        child_revision = CategoryRevision.objects.create(
            category=child_category,
            parent_revision=self.category_revision,
            revision_number=1,
            name="فرزند")
        publish_fixture_revision(child_revision)

        product = Product.objects.create(category=self.category_revision.category)
        product_revision = ProductRevision.objects.create(
            product=product,
            category_revision=self.category_revision,
            revision_number=1,
            name="محصول دسته والد")
        sale_unit = SaleUnit.objects.get(measurement_unit__code="ea")
        variant = ProductVariant.objects.create(product=product, sale_unit=sale_unit)
        variant_revision = ProductVariantRevision.objects.create(
            product_variant=variant,
            product_revision=product_revision,
            sale_unit=sale_unit,
            sale_unit_revision=sale_unit.measurement_unit.current_published_revision,
            revision_number=1,
            minimum_quantity=Decimal("1"),
            sale_increment=Decimal("1"))
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                now = timezone.now()
                variant_revision.status = "PUBLISHED"
                variant_revision.published_at = now
                variant_revision.save(update_fields=("status", "published_at"))
                product_revision.status = "PUBLISHED"
                product_revision.published_at = now
                product_revision.save(update_fields=("status", "published_at"))

    def test_published_category_requires_its_exact_parent_to_be_published(self):
        parent_category = Category.objects.create()
        parent_revision = CategoryRevision.objects.create(
            category=parent_category, revision_number=1, name="والد"
        )
        child_category = Category.objects.create()
        child_revision = CategoryRevision.objects.create(
            category=child_category,
            parent_revision=parent_revision,
            revision_number=1,
            name="فرزند")
        with self.assertRaises(ValidationError):
            publish_fixture_revision(child_revision)

    def test_product_revision_cannot_publish_without_a_published_variant(self):
        product = Product.objects.create(category=self.category_revision.category)
        revision = ProductRevision.objects.create(
            product=product,
            category_revision=self.category_revision,
            revision_number=1,
            name="محصول بدون گونه")
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                revision.status = "PUBLISHED"
                revision.published_at = timezone.now()
                revision.save(update_fields=("status", "published_at"))


class CategoryAttributeInheritanceTests(TestCase):
    def setUp(self):
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        self.definition = create_attribute_definition(actor=self.editor, 
            code="material_inheritance", scope="PRODUCT", data_type="TEXT"
        )
        revision = create_attribute_definition_revision(actor=self.editor, 
            attribute_definition_id=self.definition.pk, label="جنس"
        )
        publish_fixture_revision(revision)
        self.parent = create_category(actor=self.editor)
        self.parent_revision = create_category_revision(actor=self.editor, 
            category_id=self.parent.pk, name="والد"
        )
        self.child = create_category(actor=self.editor)
        self.child_revision = create_category_revision(actor=self.editor, 
            category_id=self.child.pk,
            name="فرزند",
            parent_revision_id=self.parent_revision.pk)

    def test_child_inherits_parent_attribute_configuration(self):
        create_category_attribute(actor=self.editor, 
            category_revision_id=self.parent_revision.pk,
            attribute_definition_id=self.definition.pk,
            is_required=True)
        effective = get_effective_category_attributes(
            category_revision_id=self.child_revision.pk
        )
        self.assertEqual([item.attribute_definition_id for item in effective], [self.definition.pk])

    def test_child_cannot_weaken_required_inherited_attribute(self):
        create_category_attribute(actor=self.editor, 
            category_revision_id=self.parent_revision.pk,
            attribute_definition_id=self.definition.pk,
            is_required=True)
        with self.assertRaises(ValidationError):
            create_category_attribute(actor=self.editor, 
                category_revision_id=self.child_revision.pk,
                attribute_definition_id=self.definition.pk,
                is_required=False)

    def test_child_cannot_disable_required_inherited_attribute(self):
        create_category_attribute(actor=self.editor, 
            category_revision_id=self.parent_revision.pk,
            attribute_definition_id=self.definition.pk,
            is_required=True)
        with self.assertRaises(ValidationError):
            create_category_attribute(actor=self.editor, 
                category_revision_id=self.child_revision.pk,
                attribute_definition_id=self.definition.pk,
                is_enabled=False,
                is_required=True)

    def test_child_can_add_an_attribute_not_present_on_parent(self):
        other = create_attribute_definition(actor=self.editor, 
            code="origin_country", scope="PRODUCT", data_type="TEXT"
        )
        revision = create_attribute_definition_revision(actor=self.editor, 
            attribute_definition_id=other.pk, label="کشور سازنده"
        )
        publish_fixture_revision(revision)
        create_category_attribute(actor=self.editor, 
            category_revision_id=self.child_revision.pk,
            attribute_definition_id=other.pk)
        effective = get_effective_category_attributes(
            category_revision_id=self.child_revision.pk
        )
        self.assertEqual({item.attribute_definition_id for item in effective}, {other.pk})



class AttributeChoiceAndCategoryRestrictionTests(TestCase):
    def setUp(self):
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        self.definition = create_attribute_definition(actor=self.editor, 
            code="color_choice", scope="VARIANT", data_type="SINGLE_CHOICE"
        )
        self.definition_revision = create_attribute_definition_revision(actor=self.editor, 
            attribute_definition_id=self.definition.pk, label="رنگ", max_choices=1
        )
        publish_fixture_revision(self.definition_revision)
        self.red = create_attribute_choice(actor=self.editor, attribute_definition_id=self.definition.pk, code="red")
        self.blue = create_attribute_choice(actor=self.editor, attribute_definition_id=self.definition.pk, code="blue")
        self.red_revision = create_attribute_choice_revision(actor=self.editor, 
            attribute_choice_id=self.red.pk, label="قرمز"
        )
        self.blue_revision = create_attribute_choice_revision(actor=self.editor, 
            attribute_choice_id=self.blue.pk, label="آبی"
        )
        publish_fixture_revision(self.red_revision)
        publish_fixture_revision(self.blue_revision)
        self.parent = create_category(actor=self.editor)
        self.parent_revision = create_category_revision(actor=self.editor, category_id=self.parent.pk, name="والد")
        self.child = create_category(actor=self.editor)
        self.child_revision = create_category_revision(actor=self.editor, 
            category_id=self.child.pk, name="فرزند",
            parent_revision_id=self.parent_revision.pk)

    def test_category_attribute_pins_exact_definition_revision(self):
        config = create_category_attribute(actor=self.editor, 
            category_revision_id=self.parent_revision.pk,
            attribute_definition_id=self.definition.pk)
        newer = create_attribute_definition_revision(actor=self.editor, 
            attribute_definition_id=self.definition.pk, label="رنگ محصول"
        )
        publish_fixture_revision(newer)
        config.refresh_from_db()
        self.assertEqual(config.attribute_definition_revision_id, self.definition_revision.pk)

    def test_choice_identity_rejects_non_choice_attribute(self):
        text_definition = create_attribute_definition(actor=self.editor, 
            code="material_text_choice", scope="PRODUCT", data_type="TEXT"
        )
        with self.assertRaises(ValidationError):
            create_attribute_choice(actor=self.editor, attribute_definition_id=text_definition.pk, code="cotton")

    def test_category_restricted_choice_set_accepts_valid_choice(self):
        config = create_category_attribute(actor=self.editor, 
            category_revision_id=self.parent_revision.pk,
            attribute_definition_id=self.definition.pk,
            allowed_choice_mode="RESTRICTED",
            allowed_choice_revision_ids=[self.red_revision.pk])
        self.assertEqual(
            list(config.allowed_choices.values_list("choice_revision_id", flat=True)),
            [self.red_revision.pk])

    def test_category_restricted_choice_set_rejects_choice_from_another_attribute(self):
        other = create_attribute_definition(actor=self.editor, 
            code="size_choice", scope="VARIANT", data_type="SINGLE_CHOICE"
        )
        other_revision = create_attribute_definition_revision(actor=self.editor, 
            attribute_definition_id=other.pk, label="سایز", max_choices=1
        )
        publish_fixture_revision(other_revision)
        foreign_choice = create_attribute_choice(actor=self.editor, attribute_definition_id=other.pk, code="large")
        foreign_revision = create_attribute_choice_revision(actor=self.editor, 
            attribute_choice_id=foreign_choice.pk, label="بزرگ"
        )
        publish_fixture_revision(foreign_revision)
        with self.assertRaises(ValidationError):
            create_category_attribute(actor=self.editor, 
                category_revision_id=self.parent_revision.pk,
                attribute_definition_id=self.definition.pk,
                allowed_choice_mode="RESTRICTED",
                allowed_choice_revision_ids=[foreign_revision.pk])

    def test_child_cannot_remove_parent_restricted_choice_policy(self):
        create_category_attribute(actor=self.editor, 
            category_revision_id=self.parent_revision.pk,
            attribute_definition_id=self.definition.pk,
            allowed_choice_mode="RESTRICTED",
            allowed_choice_revision_ids=[self.red_revision.pk])
        with self.assertRaises(ValidationError):
            create_category_attribute(actor=self.editor, 
                category_revision_id=self.child_revision.pk,
                attribute_definition_id=self.definition.pk,
                allowed_choice_mode="ALL")

    def test_child_cannot_broaden_parent_restricted_choice_set(self):
        create_category_attribute(actor=self.editor, 
            category_revision_id=self.parent_revision.pk,
            attribute_definition_id=self.definition.pk,
            allowed_choice_mode="RESTRICTED",
            allowed_choice_revision_ids=[self.red_revision.pk])
        with self.assertRaises(ValidationError):
            create_category_attribute(actor=self.editor, 
                category_revision_id=self.child_revision.pk,
                attribute_definition_id=self.definition.pk,
                allowed_choice_mode="RESTRICTED",
                allowed_choice_revision_ids=[self.blue_revision.pk])

    def test_child_can_narrow_parent_restricted_choice_set(self):
        create_category_attribute(actor=self.editor, 
            category_revision_id=self.parent_revision.pk,
            attribute_definition_id=self.definition.pk,
            allowed_choice_mode="RESTRICTED",
            allowed_choice_revision_ids=[self.red_revision.pk, self.blue_revision.pk])
        child_config = create_category_attribute(actor=self.editor, 
            category_revision_id=self.child_revision.pk,
            attribute_definition_id=self.definition.pk,
            allowed_choice_mode="RESTRICTED",
            allowed_choice_revision_ids=[self.red_revision.pk])
        self.assertEqual(child_config.allowed_choices.count(), 1)
