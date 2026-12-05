import time
from queue import Queue
from threading import Event, Thread

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, transaction
from django.test import TransactionTestCase

from catalog.models import (
    AttributeValueChoice, Category, Product, ProductModel, ProductModelAttributeValue,
)
from catalog.services import (
    create_attribute_choice, create_attribute_choice_revision,
    create_attribute_definition, create_attribute_definition_revision,
    create_category, create_category_attribute, create_category_revision,
    create_product_model_revision, create_product_revision, set_attribute_value,
)
from catalog.test_helpers import _fixture_governance_actors, publish_revision_for_test


class CatalogAttributeTriggerLockOrderTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        if connection.vendor != "postgresql":
            self.skipTest("This direct-DML lock-order proof requires PostgreSQL.")
        self.editor, _, _ = _fixture_governance_actors()
        self.category = create_category(actor=self.editor)
        self.category_revision = create_category_revision(
            category_id=self.category.pk, name="Direct DML lock order", actor=self.editor
        )
        self.product = Product.objects.create(category=self.category, created_by=self.editor)
        self.product_revision = create_product_revision(
            product_id=self.product.pk,
            category_revision_id=self.category_revision.pk,
            name="Direct DML lock order product",
            actor=self.editor,
        )
        self.product_model = ProductModel.objects.create(product=self.product, created_by=self.editor)
        self.model_revision = create_product_model_revision(
            product_model_id=self.product_model.pk,
            product_revision_id=self.product_revision.pk,
            name="Direct DML lock order model",
            model_code="direct-dml-lock-order",
            actor=self.editor,
        )
        definition = create_attribute_definition(
            code="direct_dml_model_lock_order", scope="MODEL", data_type="TEXT", actor=self.editor
        )
        definition_revision = create_attribute_definition_revision(
            attribute_definition_id=definition.pk,
            label="Direct DML model lock order",
            actor=self.editor,
        )
        publish_revision_for_test(definition_revision)
        create_category_attribute(
            category_revision_id=self.category_revision.pk,
            attribute_definition_id=definition.pk,
            actor=self.editor,
        )
        self.definition_revision_id = definition_revision.pk

    def test_direct_model_value_insert_obeys_publication_parent_to_child_lock_order(self):
        product_revision_locked = Event()
        model_lock_attempt = Event()
        direct_insert_pid = Queue()
        outcomes = Queue()
        editor_id = self.editor.pk
        product_revision_id = self.product_revision.pk
        model_revision_id = self.model_revision.pk
        definition_revision_id = self.definition_revision_id

        def publication_order_worker():
            close_old_connections()
            try:
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute("SET lock_timeout = '12s'")
                        cursor.execute(
                            "SELECT id FROM catalog_productrevision WHERE id = %s FOR UPDATE",
                            [product_revision_id],
                        )
                    product_revision_locked.set()
                    if not model_lock_attempt.wait(timeout=12):
                        raise TimeoutError("Direct-DML writer did not reach the ProductRevision lock wait.")
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT id FROM catalog_productmodelrevision WHERE id = %s FOR UPDATE",
                            [model_revision_id],
                        )
                outcomes.put(("publication_order_ok", None))
            except BaseException as exc:
                outcomes.put(("publication_order_error", repr(exc)))
            finally:
                close_old_connections()

        def direct_dml_worker():
            close_old_connections()
            try:
                if not product_revision_locked.wait(timeout=10):
                    raise TimeoutError("Publication-order worker did not lock ProductRevision.")
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute("SET lock_timeout = '12s'")
                        cursor.execute("SELECT pg_backend_pid()")
                        direct_insert_pid.put(cursor.fetchone()[0])
                    ProductModelAttributeValue.objects.create(
                        product_model_revision_id=model_revision_id,
                        attribute_definition_revision_id=definition_revision_id,
                        text_value="model-value",
                    )
                outcomes.put(("direct_insert_ok", None))
            except BaseException as exc:
                outcomes.put(("direct_insert_error", repr(exc)))
            finally:
                model_lock_attempt.set()
                close_old_connections()

        publication_thread = Thread(target=publication_order_worker, daemon=True)
        direct_thread = Thread(target=direct_dml_worker, daemon=True)
        publication_thread.start()
        self.assertTrue(product_revision_locked.wait(timeout=10))
        direct_thread.start()
        pid = direct_insert_pid.get(timeout=10)

        # Wait until the trigger is blocked by the publication transaction.
        deadline = time.monotonic() + 8
        waiting = False
        while time.monotonic() < deadline:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                    [pid],
                )
                row = cursor.fetchone()
            if row and row[0] == "Lock":
                waiting = True
                break
            time.sleep(0.05)
        self.assertTrue(waiting, "Direct-DML trigger did not contend on the held ProductRevision.")
        model_lock_attempt.set()

        publication_thread.join(timeout=20)
        direct_thread.join(timeout=20)
        self.assertFalse(publication_thread.is_alive(), "Publication-order worker did not finish.")
        self.assertFalse(direct_thread.is_alive(), "Direct-DML worker did not finish.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertEqual(
            sorted(kind for kind, _ in results),
            ["direct_insert_ok", "publication_order_ok"],
            results,
        )


    def test_direct_model_choice_insert_obeys_parent_first_lock_order(self):
        definition = create_attribute_definition(
            code="direct_dml_model_choice_lock_order",
            scope="MODEL",
            data_type="MULTIPLE_CHOICE",
            actor=self.editor,
        )
        definition_revision = create_attribute_definition_revision(
            attribute_definition_id=definition.pk,
            label="Direct DML model choice lock order",
            actor=self.editor,
            max_choices=3,
        )
        publish_revision_for_test(definition_revision)
        create_category_attribute(
            category_revision_id=self.category_revision.pk,
            attribute_definition_id=definition.pk,
            actor=self.editor,
        )
        value = set_attribute_value(
            scope="MODEL",
            owner_revision_id=self.model_revision.pk,
            attribute_definition_revision_id=definition_revision.pk,
            actor=self.editor,
        )
        choice = create_attribute_choice(
            attribute_definition_id=definition.pk,
            code="direct-dml-choice",
            actor=self.editor,
        )
        choice_revision = create_attribute_choice_revision(
            attribute_choice_id=choice.pk,
            label="Direct DML choice",
            actor=self.editor,
        )
        publish_revision_for_test(choice_revision)

        product_revision_locked = Event()
        direct_wait_observed = Event()
        direct_insert_pid = Queue()
        outcomes = Queue()
        product_revision_id = self.product_revision.pk
        model_revision_id = self.model_revision.pk
        value_id = value.pk
        choice_revision_id = choice_revision.pk

        def parent_first_worker():
            close_old_connections()
            try:
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute("SET lock_timeout = '12s'")
                        cursor.execute(
                            "SELECT id FROM catalog_productrevision WHERE id = %s FOR UPDATE",
                            [product_revision_id],
                        )
                    product_revision_locked.set()
                    if not direct_wait_observed.wait(timeout=12):
                        raise TimeoutError("Direct AttributeValueChoice writer did not reach the parent-revision wait.")
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT id FROM catalog_productmodelrevision WHERE id = %s FOR UPDATE",
                            [model_revision_id],
                        )
                        cursor.execute(
                            "SELECT id FROM catalog_productmodelattributevalue WHERE id = %s FOR UPDATE",
                            [value_id],
                        )
                outcomes.put(("parent_first_ok", None))
            except BaseException as exc:
                outcomes.put(("parent_first_error", repr(exc)))
            finally:
                close_old_connections()

        def direct_dml_worker():
            close_old_connections()
            try:
                if not product_revision_locked.wait(timeout=10):
                    raise TimeoutError("Parent-first worker did not lock ProductRevision.")
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute("SET lock_timeout = '12s'")
                        cursor.execute("SELECT pg_backend_pid()")
                        direct_insert_pid.put(cursor.fetchone()[0])
                    AttributeValueChoice.objects.create(
                        product_model_value_id=value_id,
                        choice_revision_id=choice_revision_id,
                    )
                outcomes.put(("direct_choice_insert_ok", None))
            except BaseException as exc:
                outcomes.put(("direct_choice_insert_error", repr(exc)))
            finally:
                close_old_connections()

        parent_thread = Thread(target=parent_first_worker, daemon=True)
        direct_thread = Thread(target=direct_dml_worker, daemon=True)
        parent_thread.start()
        self.assertTrue(product_revision_locked.wait(timeout=10))
        direct_thread.start()
        pid = direct_insert_pid.get(timeout=10)

        deadline = time.monotonic() + 8
        waiting = False
        while time.monotonic() < deadline:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                    [pid],
                )
                row = cursor.fetchone()
            if row and row[0] == "Lock":
                waiting = True
                break
            time.sleep(0.05)
        self.assertTrue(
            waiting,
            "Direct AttributeValueChoice INSERT did not wait on the held ProductRevision.",
        )
        direct_wait_observed.set()

        parent_thread.join(timeout=20)
        direct_thread.join(timeout=20)
        self.assertFalse(parent_thread.is_alive(), "Parent-first worker did not finish.")
        self.assertFalse(direct_thread.is_alive(), "Direct-DML worker did not finish.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertEqual(
            sorted(kind for kind, _ in results),
            ["direct_choice_insert_ok", "parent_first_ok"],
            results,
        )
        self.assertEqual(
            AttributeValueChoice.objects.filter(product_model_value_id=value_id).count(),
            1,
        )
