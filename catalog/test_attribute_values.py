from unittest.mock import patch
from django.contrib.auth import get_user_model
from catalog.test_helpers import (
    publish_revision_for_test as publish_fixture_revision,
    _fixture_governance_actors,
    ensure_test_sale_unit,
)
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import DatabaseError, close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase
from queue import Queue
from threading import Barrier, Event, Thread, current_thread
import time
from django.utils import timezone

from catalog.models import (
    AttributeValueChoice, CategoryAttribute, CategoryRevision, Product, ProductAttributeValue, ProductModel, ProductRevision)
from catalog.services import (
    create_attribute_choice, create_attribute_choice_revision,
    create_attribute_definition, create_attribute_definition_revision,
    create_category, create_category_attribute, create_category_revision,
    create_product_model_revision, create_product_revision,
    create_product_variant, create_product_variant_revision,
    set_attribute_value, set_attribute_value_choices, validate_required_attribute_values)
from measurement.models import SaleUnit


class TypedAttributeValueTests(TestCase):
    def setUp(self):
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        self.category = create_category(actor=self.editor)
        self.category_revision = create_category_revision(category_id=self.category.pk, name="دسته آزمایشی", actor=self.editor)
        self.product = Product.objects.create(category=self.category)
        self.product_revision = create_product_revision(
            product_id=self.product.pk, category_revision_id=self.category_revision.pk,
            name="محصول آزمایشی", actor=self.editor)

    def definition(self, code, scope, data_type, **kwargs):
        item = create_attribute_definition(code=code, scope=scope, data_type=data_type, actor=self.editor)
        revision = create_attribute_definition_revision(
            attribute_definition_id=item.pk, label=code, **kwargs, actor=self.editor
        )
        publish_fixture_revision(revision)
        return item, revision

    def test_product_text_value_and_required_validation(self):
        definition, revision = self.definition(
            "material_value_test", "PRODUCT", "TEXT",
            text_min_length=2, text_max_length=20)
        create_category_attribute(
            category_revision_id=self.category_revision.pk,
            attribute_definition_id=definition.pk, is_required=True, actor=self.editor)
        with self.assertRaises(ValidationError):
            validate_required_attribute_values(scope="PRODUCT", owner_revision=self.product_revision)
        value = set_attribute_value(
            scope="PRODUCT", owner_revision_id=self.product_revision.pk,
            attribute_definition_revision_id=revision.pk, text_value="cotton", actor=self.editor)
        self.assertEqual(value.text_value, "cotton")
        validate_required_attribute_values(scope="PRODUCT", owner_revision=self.product_revision)

    def test_text_pattern_is_enforced_by_attribute_value_service(self):
        definition, revision = self.definition(
            "text_pattern_value_test", "PRODUCT", "TEXT",
            text_pattern=r"[A-Z]{2}-[0-9]{4}",
        )
        create_category_attribute(
            category_revision_id=self.category_revision.pk,
            attribute_definition_id=definition.pk, actor=self.editor
        )
        with self.assertRaises(ValidationError):
            set_attribute_value(
                scope="PRODUCT", owner_revision_id=self.product_revision.pk,
                attribute_definition_revision_id=revision.pk, text_value="xAB-1234", actor=self.editor
            )
        value = set_attribute_value(
            scope="PRODUCT", owner_revision_id=self.product_revision.pk,
            attribute_definition_revision_id=revision.pk, text_value="AB-1234", actor=self.editor
        )
        self.assertEqual(value.text_value, "AB-1234")

    def test_model_scope_value_is_attached_to_model_revision(self):
        definition, revision = self.definition("model_code_value_test", "MODEL", "TEXT")
        create_category_attribute(category_revision_id=self.category_revision.pk, attribute_definition_id=definition.pk, actor=self.editor)
        model = ProductModel.objects.create(product=self.product)
        model_revision = create_product_model_revision(
            product_model_id=model.pk, product_revision_id=self.product_revision.pk, name="مدل آزمایشی", actor=self.editor
        )
        value = set_attribute_value(
            scope="MODEL", owner_revision_id=model_revision.pk,
            attribute_definition_revision_id=revision.pk, text_value="M-100", actor=self.editor)
        self.assertEqual(value.product_model_revision_id, model_revision.pk)
        updated = set_attribute_value(
            scope="MODEL", owner_revision_id=model_revision.pk,
            attribute_definition_revision_id=revision.pk, text_value="M-101", actor=self.editor)
        self.assertEqual(updated.pk, value.pk)
        self.assertEqual(updated.text_value, "M-101")

    def test_variant_decimal_value_rejects_float_and_range_violation(self):
        definition, revision = self.definition(
            "variant_weight_value_test", "VARIANT", "DECIMAL",
            decimal_min=Decimal("0.1"), decimal_max=Decimal("20.0"))
        create_category_attribute(category_revision_id=self.category_revision.pk, attribute_definition_id=definition.pk, actor=self.editor)
        unit = SaleUnit.objects.get(measurement_unit__code="ea")
        variant = create_product_variant(product_id=self.product.pk, sale_unit_id=unit.pk, actor=self.editor)
        variant_revision = create_product_variant_revision(
            product_variant_id=variant.pk, product_revision_id=self.product_revision.pk,
            minimum_quantity="1", sale_increment="1", actor=self.editor)
        for invalid in (0.5, "25"):
            with self.assertRaises(ValidationError):
                set_attribute_value(
                    scope="VARIANT", owner_revision_id=variant_revision.pk,
                    attribute_definition_revision_id=revision.pk, decimal_value=invalid, actor=self.editor)
        value = set_attribute_value(
            scope="VARIANT", owner_revision_id=variant_revision.pk,
            attribute_definition_revision_id=revision.pk, decimal_value="2.500000", actor=self.editor)
        self.assertEqual(value.decimal_value, Decimal("2.500000"))

    def test_choice_value_enforces_single_choice_and_exact_choice_identity(self):
        definition, revision = self.definition(
            "variant_color_value_test", "VARIANT", "SINGLE_CHOICE", max_choices=1
        )
        create_category_attribute(category_revision_id=self.category_revision.pk, attribute_definition_id=definition.pk, actor=self.editor)
        unit = SaleUnit.objects.get(measurement_unit__code="ea")
        variant = create_product_variant(product_id=self.product.pk, sale_unit_id=unit.pk, actor=self.editor)
        variant_revision = create_product_variant_revision(
            product_variant_id=variant.pk, product_revision_id=self.product_revision.pk,
            minimum_quantity="1", sale_increment="1", actor=self.editor)
        value = set_attribute_value(
            scope="VARIANT", owner_revision_id=variant_revision.pk,
            attribute_definition_revision_id=revision.pk, actor=self.editor)
        choice_revisions = []
        for code, label in (("red", "قرمز"), ("blue", "آبی")):
            choice = create_attribute_choice(attribute_definition_id=definition.pk, code=code, actor=self.editor)
            choice_revision = create_attribute_choice_revision(attribute_choice_id=choice.pk, label=label, actor=self.editor)
            publish_fixture_revision(choice_revision)
            choice_revisions.append(choice_revision.pk)
        set_attribute_value_choices(scope="VARIANT", value_id=value.pk, choice_revision_ids=[choice_revisions[0]], actor=self.editor)
        self.assertEqual(value.selected_choices.count(), 1)
        with self.assertRaises(ValidationError):
            set_attribute_value_choices(scope="VARIANT", value_id=value.pk, choice_revision_ids=choice_revisions, actor=self.editor)

    def test_choice_values_lock_owner_and_permission_before_value_row(self):
        definition, revision = self.definition(
            "product_choice_lock_order_test", "PRODUCT", "SINGLE_CHOICE", max_choices=1
        )
        create_category_attribute(
            category_revision_id=self.category_revision.pk,
            attribute_definition_id=definition.pk,
            actor=self.editor,
        )
        value = set_attribute_value(
            scope="PRODUCT",
            owner_revision_id=self.product_revision.pk,
            attribute_definition_revision_id=revision.pk,
            actor=self.editor,
        )
        choice = create_attribute_choice(
            attribute_definition_id=definition.pk,
            code="choice",
            actor=self.editor,
        )
        choice_revision = create_attribute_choice_revision(
            attribute_choice_id=choice.pk,
            label="گزینه",
            actor=self.editor,
        )
        publish_fixture_revision(choice_revision)

        events = []
        from catalog.services import attribute_values as value_service
        original_permission = value_service.require_catalog_permission
        original_category_lock = CategoryRevision.objects.select_for_update
        original_owner_lock = ProductRevision.objects.select_for_update
        original_value_lock = ProductAttributeValue.objects.select_for_update

        def observe_permission(*args, **kwargs):
            events.append("permission")
            return original_permission(*args, **kwargs)

        def observe_category_lock(*args, **kwargs):
            events.append("category_revision")
            return original_category_lock(*args, **kwargs)

        def observe_owner_lock(*args, **kwargs):
            events.append("owner_revision")
            return original_owner_lock(*args, **kwargs)

        def observe_value_lock(*args, **kwargs):
            events.append("value_row")
            return original_value_lock(*args, **kwargs)

        with (
            patch("catalog.services.attribute_values.require_catalog_permission", side_effect=observe_permission),
            patch.object(CategoryRevision.objects, "select_for_update", side_effect=observe_category_lock),
            patch.object(ProductRevision.objects, "select_for_update", side_effect=observe_owner_lock),
            patch.object(ProductAttributeValue.objects, "select_for_update", side_effect=observe_value_lock),
        ):
            set_attribute_value_choices(
                scope="PRODUCT",
                value_id=value.pk,
                choice_revision_ids=[choice_revision.pk],
                actor=self.editor,
            )

        self.assertEqual(
            events, ["category_revision", "owner_revision", "permission", "value_row"]
        )

    def test_database_rejects_wrong_scope_and_multiple_payloads(self):
        from catalog.models import ProductAttributeValue
        model_definition, model_revision = self.definition("model_scope_guard_test", "MODEL", "TEXT")
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductAttributeValue.objects.bulk_create([ProductAttributeValue(
                product_revision=self.product_revision,
                attribute_definition_revision=model_revision,
                text_value="wrong scope")])
        product_definition, product_revision = self.definition("product_payload_guard_test", "PRODUCT", "TEXT")
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductAttributeValue.objects.bulk_create([ProductAttributeValue(
                product_revision=self.product_revision,
                attribute_definition_revision=product_revision,
                text_value="valid",
                integer_value=4)])


    def test_database_rejects_value_for_disabled_or_unconfigured_attribute(self):
        definition, revision = self.definition("disabled_value_guard_test", "PRODUCT", "TEXT")
        CategoryAttribute.objects.create(
            category_revision=self.category_revision,
            attribute_definition=definition,
            attribute_definition_revision=revision,
            is_enabled=False)
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductAttributeValue.objects.bulk_create([ProductAttributeValue(
                product_revision=self.product_revision,
                attribute_definition_revision=revision,
                text_value="must fail")])

        unconfigured_definition, unconfigured_revision = self.definition(
            "unconfigured_value_guard_test", "PRODUCT", "TEXT"
        )
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductAttributeValue.objects.bulk_create([ProductAttributeValue(
                product_revision=self.product_revision,
                attribute_definition_revision=unconfigured_revision,
                text_value="must fail")])

    def test_database_enforces_numeric_attribute_bounds(self):
        definition, revision = self.definition(
            "bounded_integer_guard_test", "PRODUCT", "INTEGER",
            integer_min=2, integer_max=5)
        create_category_attribute(
            category_revision_id=self.category_revision.pk,
            attribute_definition_id=definition.pk, actor=self.editor)
        with self.assertRaises(DatabaseError), transaction.atomic():
            ProductAttributeValue.objects.bulk_create([ProductAttributeValue(
                product_revision=self.product_revision,
                attribute_definition_revision=revision,
                integer_value=9)])

    def test_database_enforces_restricted_category_choices(self):
        definition, revision = self.definition(
            "restricted_choice_guard_test", "PRODUCT", "MULTIPLE_CHOICE", max_choices=3
        )
        choices = []
        for code in ("allowed", "blocked"):
            identity = create_attribute_choice(attribute_definition_id=definition.pk, code=code, actor=self.editor)
            choice_revision = create_attribute_choice_revision(
                attribute_choice_id=identity.pk, label=code, actor=self.editor
            )
            publish_fixture_revision(choice_revision)
            choices.append(choice_revision)

        create_category_attribute(
            category_revision_id=self.category_revision.pk,
            attribute_definition_id=definition.pk,
            allowed_choice_mode="RESTRICTED",
            allowed_choice_revision_ids=[choices[0].pk], actor=self.editor)
        value = set_attribute_value(
            scope="PRODUCT", owner_revision_id=self.product_revision.pk,
            attribute_definition_revision_id=revision.pk, actor=self.editor)
        with self.assertRaises(DatabaseError), transaction.atomic():
            AttributeValueChoice.objects.bulk_create([AttributeValueChoice(
                product_value=value,
                choice_revision=choices[1])])

    def test_database_rejects_updating_existing_choice_selection(self):
        definition, revision = self.definition(
            "immutable_choice_selection_guard_test", "PRODUCT", "MULTIPLE_CHOICE"
        )
        create_category_attribute(
            category_revision_id=self.category_revision.pk,
            attribute_definition_id=definition.pk, actor=self.editor)
        choices = []
        for code in ("first", "second"):
            identity = create_attribute_choice(attribute_definition_id=definition.pk, code=code, actor=self.editor)
            choice_revision = create_attribute_choice_revision(
                attribute_choice_id=identity.pk, label=code, actor=self.editor
            )
            publish_fixture_revision(choice_revision)
            choices.append(choice_revision)
        value = set_attribute_value(
            scope="PRODUCT", owner_revision_id=self.product_revision.pk,
            attribute_definition_revision_id=revision.pk, actor=self.editor)
        set_attribute_value_choices(
            scope="PRODUCT", value_id=value.pk, choice_revision_ids=[choices[0].pk], actor=self.editor
        )
        selection = AttributeValueChoice.objects.get(product_value=value)
        with self.assertRaises(DatabaseError), transaction.atomic():
            AttributeValueChoice.objects.filter(pk=selection.pk).update(
                choice_revision=choices[1]
            )

    def test_database_prevents_child_category_from_removing_restricted_policy(self):
        definition, revision = self.definition(
            "inherited_restricted_guard_test", "PRODUCT", "SINGLE_CHOICE", max_choices=1
        )
        identity = create_attribute_choice(attribute_definition_id=definition.pk, code="parent_allowed", actor=self.editor)
        choice_revision = create_attribute_choice_revision(
            attribute_choice_id=identity.pk, label="مجاز", actor=self.editor
        )
        publish_fixture_revision(choice_revision)
        create_category_attribute(
            category_revision_id=self.category_revision.pk,
            attribute_definition_id=definition.pk,
            allowed_choice_mode="RESTRICTED",
            allowed_choice_revision_ids=[choice_revision.pk], actor=self.editor)
        publish_fixture_revision(self.category_revision)

        child_category = create_category(actor=self.editor)
        child_revision = create_category_revision(
            category_id=child_category.pk,
            name="زیر دسته",
            parent_revision_id=self.category_revision.pk, actor=self.editor)
        with self.assertRaises(DatabaseError), transaction.atomic():
            CategoryAttribute.objects.create(
                category_revision=child_revision,
                attribute_definition=definition,
                attribute_definition_revision=revision,
                allowed_choice_mode="ALL")

    def test_database_requires_required_attributes_before_product_publication(self):
        definition, revision = self.definition(
            "required_publication_guard_test", "PRODUCT", "TEXT"
        )
        create_category_attribute(
            category_revision_id=self.category_revision.pk,
            attribute_definition_id=definition.pk,
            is_required=True, actor=self.editor)
        publish_fixture_revision(self.category_revision)

        with self.assertRaises(DatabaseError), transaction.atomic():
            type(self.product_revision).objects.filter(pk=self.product_revision.pk).update(
                status="PUBLISHED",
                published_at=timezone.now())


    def test_database_enforces_single_choice_and_max_choice_cardinality(self):
        single_definition, single_revision = self.definition(
            "single_choice_database_cardinality_test", "PRODUCT", "SINGLE_CHOICE"
        )
        create_category_attribute(
            category_revision_id=self.category_revision.pk,
            attribute_definition_id=single_definition.pk, actor=self.editor
        )
        single_value = set_attribute_value(
            scope="PRODUCT",
            owner_revision_id=self.product_revision.pk,
            attribute_definition_revision_id=single_revision.pk, actor=self.editor
        )
        single_choices = []
        for code in ("single_first", "single_second"):
            identity = create_attribute_choice(
                attribute_definition_id=single_definition.pk, code=code, actor=self.editor
            )
            choice_revision = create_attribute_choice_revision(
                attribute_choice_id=identity.pk, label=code, actor=self.editor
            )
            publish_fixture_revision(choice_revision)
            single_choices.append(choice_revision)

        AttributeValueChoice.objects.bulk_create([
            AttributeValueChoice(product_value=single_value, choice_revision=single_choices[0])
        ])
        with self.assertRaises(DatabaseError), transaction.atomic():
            AttributeValueChoice.objects.bulk_create([
                AttributeValueChoice(product_value=single_value, choice_revision=single_choices[1])
            ])

        multiple_definition, multiple_revision = self.definition(
            "multiple_choice_database_cardinality_test",
            "PRODUCT",
            "MULTIPLE_CHOICE",
            max_choices=2,
        )
        create_category_attribute(
            category_revision_id=self.category_revision.pk,
            attribute_definition_id=multiple_definition.pk, actor=self.editor
        )
        multiple_value = set_attribute_value(
            scope="PRODUCT",
            owner_revision_id=self.product_revision.pk,
            attribute_definition_revision_id=multiple_revision.pk, actor=self.editor
        )
        multiple_choices = []
        for code in ("multiple_first", "multiple_second", "multiple_third"):
            identity = create_attribute_choice(
                attribute_definition_id=multiple_definition.pk, code=code, actor=self.editor
            )
            choice_revision = create_attribute_choice_revision(
                attribute_choice_id=identity.pk, label=code, actor=self.editor
            )
            publish_fixture_revision(choice_revision)
            multiple_choices.append(choice_revision)

        AttributeValueChoice.objects.bulk_create([
            AttributeValueChoice(product_value=multiple_value, choice_revision=choice)
            for choice in multiple_choices[:2]
        ])
        with self.assertRaises(DatabaseError), transaction.atomic():
            AttributeValueChoice.objects.bulk_create([
                AttributeValueChoice(product_value=multiple_value, choice_revision=multiple_choices[2])
            ])


class AttributeChoiceCardinalityConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        if connection.vendor != "postgresql":
            self.skipTest("This concurrency test requires PostgreSQL row-level locking.")

        self.category = create_category(actor=self.editor)
        self.category_revision = create_category_revision(
            category_id=self.category.pk, name="دسته هم‌زمان", actor=self.editor
        )
        self.product = Product.objects.create(category=self.category)
        self.product_revision = create_product_revision(
            product_id=self.product.pk,
            category_revision_id=self.category_revision.pk,
            name="محصول هم‌زمان",
            actor=self.editor,
        )
        definition = create_attribute_definition(
            code="concurrent_choice_cardinality_test",
            scope="PRODUCT",
            data_type="MULTIPLE_CHOICE", actor=self.editor
        )
        definition_revision = create_attribute_definition_revision(
            attribute_definition_id=definition.pk,
            label="انتخاب هم‌زمان",
            max_choices=1, actor=self.editor
        )
        publish_fixture_revision(definition_revision)
        self.definition_revision = definition_revision
        create_category_attribute(
            category_revision_id=self.category_revision.pk,
            attribute_definition_id=definition.pk, actor=self.editor
        )
        self.value = set_attribute_value(
            scope="PRODUCT",
            owner_revision_id=self.product_revision.pk,
            attribute_definition_revision_id=definition_revision.pk, actor=self.editor
        )
        self.choice_ids = []
        for code in ("concurrent_first", "concurrent_second"):
            choice = create_attribute_choice(
                attribute_definition_id=definition.pk, code=code, actor=self.editor
            )
            choice_revision = create_attribute_choice_revision(
                attribute_choice_id=choice.pk, label=code, actor=self.editor
            )
            publish_fixture_revision(choice_revision)
            self.choice_ids.append(choice_revision.pk)

    def test_scalar_and_choice_updates_do_not_invert_value_owner_locks(self):
        scalar_permission_locked = Event()
        allow_scalar_to_continue = Event()
        outcomes = Queue()
        pid_queue = Queue()
        editor_id = self.editor.pk
        owner_revision_id = self.product_revision.pk
        definition_revision_id = self.definition_revision.pk
        value_id = self.value.pk
        choice_revision_id = self.choice_ids[0]

        from catalog.services import attribute_values as value_service
        original_permission = value_service.require_catalog_permission

        def observe_permission(*args, **kwargs):
            result = original_permission(*args, **kwargs)
            if current_thread().name == "attribute-scalar-writer":
                scalar_permission_locked.set()
                if not allow_scalar_to_continue.wait(timeout=15):
                    raise TimeoutError("Timed out releasing scalar attribute writer.")
            return result

        def scalar_worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    pid_queue.put(("scalar", cursor.fetchone()[0]))
                actor = get_user_model().objects.get(pk=editor_id)
                set_attribute_value(
                    scope="PRODUCT",
                    owner_revision_id=owner_revision_id,
                    attribute_definition_revision_id=definition_revision_id,
                    actor=actor,
                )
                outcomes.put(("scalar_updated", None))
            except BaseException as exc:
                outcomes.put(("scalar_error", exc))
            finally:
                close_old_connections()

        def choice_worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    pid_queue.put(("choice", cursor.fetchone()[0]))
                actor = get_user_model().objects.get(pk=editor_id)
                set_attribute_value_choices(
                    scope="PRODUCT",
                    value_id=value_id,
                    choice_revision_ids=[choice_revision_id],
                    actor=actor,
                )
                outcomes.put(("choices_updated", None))
            except BaseException as exc:
                outcomes.put(("choices_error", exc))
            finally:
                close_old_connections()

        scalar_thread = Thread(target=scalar_worker, name="attribute-scalar-writer", daemon=True)
        choice_thread = Thread(target=choice_worker, name="attribute-choice-writer", daemon=True)

        with patch(
            "catalog.services.attribute_values.require_catalog_permission",
            side_effect=observe_permission,
        ):
            scalar_thread.start()
            try:
                self.assertTrue(
                    scalar_permission_locked.wait(timeout=10),
                    "Scalar writer did not acquire owner and permission locks.",
                )
                choice_thread.start()
                choice_pid = None
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and choice_pid is None:
                    try:
                        kind, pid = pid_queue.get(timeout=0.1)
                    except Exception:
                        continue
                    if kind == "choice":
                        choice_pid = pid
                self.assertIsNotNone(choice_pid, "Choice writer did not expose its PostgreSQL backend.")
                waiting_on_lock = False
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                            [choice_pid],
                        )
                        row = cursor.fetchone()
                    if row and row[0] == "Lock":
                        waiting_on_lock = True
                        break
                    time.sleep(0.05)
                self.assertTrue(waiting_on_lock, "Choice writer did not block on the owner/value lock.")
            finally:
                allow_scalar_to_continue.set()

        scalar_thread.join(timeout=25)
        choice_thread.join(timeout=25)
        self.assertFalse(scalar_thread.is_alive(), "Scalar attribute writer deadlocked.")
        self.assertFalse(choice_thread.is_alive(), "Choice attribute writer deadlocked.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertTrue(any(kind == "scalar_updated" for kind, _ in results), results)
        self.assertTrue(any(kind == "choices_updated" for kind, _ in results), results)


    def test_scalar_value_update_does_not_deadlock_with_category_attribute_creation(self):
        definition = create_attribute_definition(
            code="category_lock_scalar_writer",
            scope="PRODUCT",
            data_type="TEXT",
            actor=self.editor,
        )
        definition_revision = create_attribute_definition_revision(
            attribute_definition_id=definition.pk,
            label="Category lock scalar",
            actor=self.editor,
        )
        publish_fixture_revision(definition_revision)
        create_category_attribute(
            category_revision_id=self.category_revision.pk,
            attribute_definition_id=definition.pk,
            actor=self.editor,
        )
        value = set_attribute_value(
            scope="PRODUCT",
            owner_revision_id=self.product_revision.pk,
            attribute_definition_revision_id=definition_revision.pk,
            actor=self.editor,
            text_value="before",
        )

        competing_definition = create_attribute_definition(
            code="category_lock_config_writer",
            scope="PRODUCT",
            data_type="TEXT",
            actor=self.editor,
        )
        competing_revision = create_attribute_definition_revision(
            attribute_definition_id=competing_definition.pk,
            label="Category lock config",
            actor=self.editor,
        )
        publish_fixture_revision(competing_revision)

        permission_locked = Event()
        release_value_writer = Event()
        outcomes = Queue()
        config_pid_queue = Queue()
        editor_id = self.editor.pk
        owner_revision_id = self.product_revision.pk
        definition_revision_id = definition_revision.pk

        from catalog.services import attribute_values as value_service
        original_permission = value_service.require_catalog_permission

        def pause_after_permission(*args, **kwargs):
            result = original_permission(*args, **kwargs)
            if current_thread().name == "attribute-value-scalar-writer":
                permission_locked.set()
                if not release_value_writer.wait(timeout=15):
                    raise TimeoutError("Timed out releasing scalar attribute writer.")
            return result

        def scalar_worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                actor = get_user_model().objects.get(pk=editor_id)
                set_attribute_value(
                    scope="PRODUCT",
                    owner_revision_id=owner_revision_id,
                    attribute_definition_revision_id=definition_revision_id,
                    actor=actor,
                    text_value="after",
                )
                outcomes.put(("value_updated", None))
            except BaseException as exc:
                outcomes.put(("value_error", exc))
            finally:
                close_old_connections()

        def config_worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    config_pid_queue.put(cursor.fetchone()[0])
                actor = get_user_model().objects.get(pk=editor_id)
                create_category_attribute(
                    category_revision_id=self.category_revision.pk,
                    attribute_definition_id=competing_definition.pk,
                    actor=actor,
                )
                outcomes.put(("config_created", None))
            except BaseException as exc:
                outcomes.put(("config_error", exc))
            finally:
                close_old_connections()

        value_thread = Thread(target=scalar_worker, name="attribute-value-scalar-writer", daemon=True)
        config_thread = Thread(target=config_worker, name="category-attribute-config-writer", daemon=True)
        with patch(
            "catalog.services.attribute_values.require_catalog_permission",
            side_effect=pause_after_permission,
        ):
            value_thread.start()
            try:
                self.assertTrue(
                    permission_locked.wait(timeout=10),
                    "Scalar value writer did not reach its permission-lock barrier.",
                )
                config_thread.start()
                config_pid = config_pid_queue.get(timeout=10)
                waiting_on_lock = False
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                            [config_pid],
                        )
                        row = cursor.fetchone()
                    if row and row[0] == "Lock":
                        waiting_on_lock = True
                        break
                    time.sleep(0.05)
                self.assertTrue(
                    waiting_on_lock,
                    "CategoryAttribute writer did not wait on the shared lock graph.",
                )
            finally:
                release_value_writer.set()

        value_thread.join(timeout=25)
        config_thread.join(timeout=25)
        self.assertFalse(value_thread.is_alive(), "Scalar value writer deadlocked.")
        self.assertFalse(config_thread.is_alive(), "CategoryAttribute writer deadlocked.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertTrue(any(kind == "value_updated" for kind, _ in results), results)
        self.assertTrue(any(kind == "config_created" for kind, _ in results), results)
        value.refresh_from_db()
        self.assertEqual(value.text_value, "after")

    def test_variant_value_update_follows_publication_parent_to_child_lock_order(self):
        sale_unit = ensure_test_sale_unit()
        variant = create_product_variant(
            product_id=self.product.pk, sale_unit_id=sale_unit.pk, actor=self.editor
        )
        variant_revision = create_product_variant_revision(
            product_variant_id=variant.pk,
            product_revision_id=self.product_revision.pk,
            minimum_quantity="1",
            sale_increment="1",
            actor=self.editor,
        )
        definition = create_attribute_definition(
            code="variant_publication_lock_order",
            scope="VARIANT",
            data_type="TEXT",
            actor=self.editor,
        )
        definition_revision = create_attribute_definition_revision(
            attribute_definition_id=definition.pk,
            label="Variant publication lock order",
            actor=self.editor,
        )
        publish_fixture_revision(definition_revision)
        create_category_attribute(
            category_revision_id=self.category_revision.pk,
            attribute_definition_id=definition.pk,
            actor=self.editor,
        )
        value = set_attribute_value(
            scope="VARIANT",
            owner_revision_id=variant_revision.pk,
            attribute_definition_revision_id=definition_revision.pk,
            actor=self.editor,
            text_value="before",
        )

        permission_locked = Event()
        release_value_writer = Event()
        outcomes = Queue()
        publication_pid_queue = Queue()
        editor_id = self.editor.pk
        category_revision_id = self.category_revision.pk
        product_revision_id = self.product_revision.pk
        variant_revision_id = variant_revision.pk
        definition_revision_id = definition_revision.pk

        from catalog.services import attribute_values as value_service
        original_permission = value_service.require_catalog_permission

        def pause_after_permission(*args, **kwargs):
            result = original_permission(*args, **kwargs)
            if current_thread().name == "variant-attribute-value-writer":
                permission_locked.set()
                if not release_value_writer.wait(timeout=15):
                    raise TimeoutError("Timed out releasing Variant attribute writer.")
            return result

        def value_worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                actor = get_user_model().objects.get(pk=editor_id)
                set_attribute_value(
                    scope="VARIANT",
                    owner_revision_id=variant_revision_id,
                    attribute_definition_revision_id=definition_revision_id,
                    actor=actor,
                    text_value="after",
                )
                outcomes.put(("value_updated", None))
            except BaseException as exc:
                outcomes.put(("value_error", exc))
            finally:
                close_old_connections()

        def publication_lock_worker():
            close_old_connections()
            try:
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute("SET lock_timeout = '8s'")
                        cursor.execute("SELECT pg_backend_pid()")
                        publication_pid_queue.put(cursor.fetchone()[0])
                        # Same revision priority used by publication groups:
                        # CategoryRevision -> ProductRevision -> VariantRevision.
                        cursor.execute(
                            "SELECT id FROM catalog_categoryrevision WHERE id = %s FOR UPDATE",
                            [category_revision_id],
                        )
                        cursor.execute(
                            "SELECT id FROM catalog_productrevision WHERE id = %s FOR UPDATE",
                            [product_revision_id],
                        )
                        cursor.execute(
                            "SELECT id FROM catalog_productvariantrevision WHERE id = %s FOR UPDATE",
                            [variant_revision_id],
                        )
                outcomes.put(("publication_locks_acquired", None))
            except BaseException as exc:
                outcomes.put(("publication_lock_error", exc))
            finally:
                close_old_connections()

        value_thread = Thread(target=value_worker, name="variant-attribute-value-writer", daemon=True)
        publication_thread = Thread(
            target=publication_lock_worker, name="publication-revision-lock-worker", daemon=True
        )
        with patch(
            "catalog.services.attribute_values.require_catalog_permission",
            side_effect=pause_after_permission,
        ):
            value_thread.start()
            try:
                self.assertTrue(
                    permission_locked.wait(timeout=10),
                    "Variant value writer did not reach its permission-lock barrier.",
                )
                publication_thread.start()
                publication_pid = publication_pid_queue.get(timeout=10)
                waiting_on_lock = False
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                            [publication_pid],
                        )
                        row = cursor.fetchone()
                    if row and row[0] == "Lock":
                        waiting_on_lock = True
                        break
                    time.sleep(0.05)
                self.assertTrue(
                    waiting_on_lock,
                    "Publication-order lock worker did not contend with the Variant writer.",
                )
            finally:
                release_value_writer.set()

        value_thread.join(timeout=25)
        publication_thread.join(timeout=25)
        self.assertFalse(value_thread.is_alive(), "Variant attribute writer deadlocked.")
        self.assertFalse(publication_thread.is_alive(), "Publication lock worker deadlocked.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertTrue(any(kind == "value_updated" for kind, _ in results), results)
        self.assertTrue(
            any(kind == "publication_locks_acquired" for kind, _ in results), results
        )
        value.refresh_from_db()
        self.assertEqual(value.text_value, "after")

    def test_concurrent_direct_inserts_cannot_exceed_max_choices(self):
        barrier = Barrier(2)
        outcomes = Queue()
        value_id = self.value.pk

        def insert_choice(choice_id):
            close_old_connections()
            try:
                barrier.wait(timeout=15)
                with transaction.atomic():
                    AttributeValueChoice.objects.create(
                        product_value_id=value_id,
                        choice_revision_id=choice_id,
                    )
                outcomes.put(("inserted", choice_id, None))
            except BaseException as exc:
                outcomes.put(("rejected", choice_id, exc))
            finally:
                close_old_connections()

        threads = [
            Thread(target=insert_choice, args=(choice_id,), daemon=True)
            for choice_id in self.choice_ids
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertFalse(
            any(thread.is_alive() for thread in threads),
            "Concurrent choice inserts deadlocked or timed out.",
        )
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        inserted = [item for item in results if item[0] == "inserted"]
        rejected = [item for item in results if item[0] == "rejected"]
        self.assertEqual(len(inserted), 1, results)
        self.assertEqual(len(rejected), 1, results)
        self.assertIsInstance(rejected[0][2], DatabaseError)
        self.assertEqual(
            AttributeValueChoice.objects.filter(product_value_id=value_id).count(),
            1,
        )


    def test_choice_update_does_not_lock_joined_definition_rows_after_permission(self):
        permission_locked = Event()
        release_choice_writer = Event()
        outcomes = Queue()
        revision_pid_queue = Queue()
        editor_id = self.editor.pk
        definition_id = self.definition_revision.attribute_definition_id
        value_id = self.value.pk
        choice_revision_id = self.choice_ids[0]

        from catalog.services import attribute_values as value_service
        original_permission = value_service.require_catalog_permission

        def pause_after_permission(*args, **kwargs):
            result = original_permission(*args, **kwargs)
            if current_thread().name == "attribute-choice-definition-lock-test":
                permission_locked.set()
                if not release_choice_writer.wait(timeout=20):
                    raise TimeoutError("Timed out releasing attribute choice writer.")
            return result

        def choice_worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '15s'")
                actor = get_user_model().objects.get(pk=editor_id)
                set_attribute_value_choices(
                    scope="PRODUCT",
                    value_id=value_id,
                    choice_revision_ids=[choice_revision_id],
                    actor=actor,
                )
                outcomes.put(("choices_updated", None))
            except BaseException as exc:
                outcomes.put(("choices_error", exc))
            finally:
                close_old_connections()

        def definition_revision_worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '15s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    revision_pid_queue.put(cursor.fetchone()[0])
                actor = get_user_model().objects.get(pk=editor_id)
                create_attribute_definition_revision(
                    attribute_definition_id=definition_id,
                    label="Concurrent definition revision",
                    actor=actor,
                )
                outcomes.put(("definition_revision_created", None))
            except BaseException as exc:
                outcomes.put(("definition_revision_error", exc))
            finally:
                close_old_connections()

        choice_thread = Thread(
            target=choice_worker,
            name="attribute-choice-definition-lock-test",
            daemon=True,
        )
        revision_thread = Thread(
            target=definition_revision_worker,
            name="attribute-definition-revision-writer",
            daemon=True,
        )

        with patch(
            "catalog.services.attribute_values.require_catalog_permission",
            side_effect=pause_after_permission,
        ):
            choice_thread.start()
            try:
                self.assertTrue(
                    permission_locked.wait(timeout=10),
                    "Choice writer did not acquire the shared permission Assignment.",
                )
                revision_thread.start()
                revision_pid = revision_pid_queue.get(timeout=10)
                waiting_on_assignment = False
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            SELECT wait_event_type, query
                              FROM pg_stat_activity
                             WHERE pid = %s
                            """,
                            [revision_pid],
                        )
                        row = cursor.fetchone()
                    if (
                        row
                        and row[0] == "Lock"
                        and "catalog_catalogroleassignment" in row[1]
                    ):
                        waiting_on_assignment = True
                        break
                    time.sleep(0.05)
                self.assertTrue(
                    waiting_on_assignment,
                    "Definition revision writer did not wait on the Assignment held by the choice writer.",
                )
            finally:
                release_choice_writer.set()

        choice_thread.join(timeout=25)
        revision_thread.join(timeout=25)
        self.assertFalse(choice_thread.is_alive(), "Attribute choice writer deadlocked.")
        self.assertFalse(revision_thread.is_alive(), "Definition revision writer deadlocked.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertTrue(any(kind == "choices_updated" for kind, _ in results), results)
        self.assertTrue(
            any(kind == "definition_revision_created" for kind, _ in results),
            results,
        )
