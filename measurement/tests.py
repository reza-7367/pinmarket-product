from decimal import Decimal
from queue import Queue
from threading import Event, Thread
import time

from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase, skipUnlessDBFeature

from .models import MeasurementDimension, MeasurementUnit, MeasurementUnitRevision, SaleUnit
from .services import (
    create_measurement_unit,
    create_measurement_unit_revision,
    deactivate_measurement_unit,
    publish_measurement_unit_revision,
)


class MeasurementRegistrySeedTests(TestCase):
    def test_initial_dimensions_and_units_are_seeded_with_revision_one(self):
        self.assertEqual(
            set(MeasurementDimension.objects.values_list("code", flat=True)),
            {"MASS", "VOLUME", "LENGTH", "COUNT"},
        )
        expected = {
            "kg": ("MASS", Decimal("1")),
            "g": ("MASS", Decimal("0.001")),
            "L": ("VOLUME", Decimal("1")),
            "mL": ("VOLUME", Decimal("0.001")),
            "m": ("LENGTH", Decimal("1")),
            "cm": ("LENGTH", Decimal("0.01")),
            "mm": ("LENGTH", Decimal("0.001")),
            "ea": ("COUNT", Decimal("1")),
        }
        units = {
            unit.code: (
                unit.dimension.code,
                unit.current_published_revision.to_base_factor,
            )
            for unit in MeasurementUnit.objects.select_related(
                "dimension", "current_published_revision"
            )
        }
        self.assertEqual(units, expected)
        self.assertEqual(SaleUnit.objects.count(), len(expected))
        self.assertTrue(
            all(
                unit.current_published_revision.revision_number == 1
                and unit.current_published_revision.status == "PUBLISHED"
                for unit in MeasurementUnit.objects.select_related("current_published_revision")
            )
        )

    def test_each_dimension_has_exactly_one_base_unit_with_factor_one(self):
        for dimension in MeasurementDimension.objects.all():
            base_units = dimension.units.filter(is_base_unit=True)
            self.assertEqual(base_units.count(), 1)
            revision = base_units.get().current_published_revision
            self.assertEqual(revision.to_base_factor, Decimal("1"))

    def test_conversion_uses_explicit_decimal_revisions(self):
        grams = MeasurementUnit.objects.get(code="g").current_published_revision
        kilograms = MeasurementUnit.objects.get(code="kg").current_published_revision
        millilitres = MeasurementUnit.objects.get(code="mL").current_published_revision
        litres = MeasurementUnit.objects.get(code="L").current_published_revision
        self.assertEqual(grams.convert_value_to(Decimal("1250"), kilograms), Decimal("1.250"))
        self.assertEqual(millilitres.convert_value_to(Decimal("750"), litres), Decimal("0.750"))

    def test_cross_dimension_conversion_is_rejected(self):
        kilograms = MeasurementUnit.objects.get(code="kg").current_published_revision
        litres = MeasurementUnit.objects.get(code="L").current_published_revision
        with self.assertRaises(ValidationError):
            kilograms.convert_value_to(Decimal("1"), litres)

    def test_binary_float_and_bool_are_rejected(self):
        grams = MeasurementUnit.objects.get(code="g").current_published_revision
        kilograms = MeasurementUnit.objects.get(code="kg").current_published_revision
        for value in (0.1, True):
            with self.assertRaises(TypeError):
                grams.convert_value_to(value, kilograms)

    def test_non_finite_values_are_rejected(self):
        grams = MeasurementUnit.objects.get(code="g").current_published_revision
        kilograms = MeasurementUnit.objects.get(code="kg").current_published_revision
        with self.assertRaises(ValidationError):
            grams.convert_value_to(Decimal("NaN"), kilograms)
        with self.assertRaises(ValidationError):
            grams.convert_value_to(Decimal("Infinity"), kilograms)

    def test_values_beyond_numeric_18_6_are_rejected(self):
        grams = MeasurementUnit.objects.get(code="g").current_published_revision
        kilograms = MeasurementUnit.objects.get(code="kg").current_published_revision
        with self.assertRaises(ValidationError):
            grams.convert_value_to(Decimal("0.0000001"), kilograms)
        with self.assertRaises(ValidationError):
            grams.convert_value_to(Decimal("1000000000000"), kilograms)

    def test_conversion_requires_published_revisions(self):
        unit = MeasurementUnit.objects.get(code="g")
        draft = create_measurement_unit_revision(
            measurement_unit_id=unit.pk,
            name="Gram draft",
            symbol="g",
            to_base_factor=Decimal("0.001"),
        )
        target = MeasurementUnit.objects.get(code="kg").current_published_revision
        with self.assertRaises(ValidationError):
            draft.convert_value_to(Decimal("1000"), target)


class MeasurementRevisionLifecycleTests(TestCase):
    def test_new_revision_is_monotonic_and_old_revision_remains_immutable(self):
        unit = MeasurementUnit.objects.get(code="g")
        old_revision = unit.current_published_revision
        draft = create_measurement_unit_revision(
            measurement_unit_id=unit.pk,
            name="Gram revised",
            symbol="g",
            to_base_factor=Decimal("0.002"),
        )
        self.assertEqual(draft.revision_number, 2)
        self.assertEqual(unit.current_published_revision_id, old_revision.pk)

        published = publish_measurement_unit_revision(revision_id=draft.pk)
        unit.refresh_from_db()
        self.assertEqual(unit.current_published_revision_id, published.pk)
        self.assertEqual(old_revision.to_base_factor, Decimal("0.001"))
        self.assertEqual(published.to_base_factor, Decimal("0.002"))

        kilogram_revision = MeasurementUnit.objects.get(code="kg").current_published_revision
        self.assertEqual(
            old_revision.convert_value_to(Decimal("1000"), kilogram_revision),
            Decimal("1.000"),
        )
        self.assertEqual(
            published.convert_value_to(Decimal("1000"), kilogram_revision),
            Decimal("2.000"),
        )

    def test_published_revision_cannot_be_changed_or_deleted_through_model(self):
        revision = MeasurementUnit.objects.get(code="g").current_published_revision
        revision.name = "Changed"
        with self.assertRaises(ValidationError):
            revision.save()
        revision.refresh_from_db()
        with self.assertRaises(ValidationError):
            revision.delete()

    def test_base_unit_can_be_created_and_its_revision_counter_can_advance(self):
        unit = MeasurementUnit.objects.get(code="kg")
        self.assertTrue(unit.is_active)
        self.assertEqual(unit.last_revision_number, 1)
        draft = create_measurement_unit_revision(
            measurement_unit_id=unit.pk,
            name="Kilogram revised",
            symbol="kg",
            to_base_factor=Decimal("1"),
        )
        unit.refresh_from_db()
        self.assertEqual(unit.last_revision_number, 2)
        self.assertTrue(unit.is_active)
        self.assertEqual(unit.current_published_revision.revision_number, 1)
        self.assertEqual(draft.revision_number, 2)

    def test_base_unit_factor_must_remain_exactly_one(self):
        unit = MeasurementUnit.objects.get(code="kg")
        with self.assertRaises(ValidationError):
            create_measurement_unit_revision(
                measurement_unit_id=unit.pk,
                name="Kilogram invalid",
                symbol="kg",
                to_base_factor=Decimal("2"),
            )

    def test_deleted_draft_revision_number_is_never_reused(self):
        unit = MeasurementUnit.objects.get(code="g")
        draft = create_measurement_unit_revision(
            measurement_unit_id=unit.pk,
            name="Temporary gram",
            symbol="g",
            to_base_factor=Decimal("0.001"),
        )
        self.assertEqual(draft.revision_number, 2)
        draft.delete()
        next_draft = create_measurement_unit_revision(
            measurement_unit_id=unit.pk,
            name="Next gram",
            symbol="g",
            to_base_factor=Decimal("0.001"),
        )
        self.assertEqual(next_draft.revision_number, 3)

    def test_base_unit_cannot_be_deactivated_after_activation(self):
        unit = MeasurementUnit.objects.get(code="kg")
        unit.is_active = False
        with self.assertRaises(ValidationError):
            unit.save(update_fields=("is_active",))

    def test_deactivation_does_not_break_historical_conversion(self):
        grams = MeasurementUnit.objects.get(code="g")
        kilograms = MeasurementUnit.objects.get(code="kg").current_published_revision
        pinned_revision = grams.current_published_revision
        deactivate_measurement_unit(measurement_unit_id=grams.pk)
        grams.refresh_from_db()
        self.assertFalse(grams.is_active)
        self.assertEqual(
            pinned_revision.convert_value_to(Decimal("500"), kilograms),
            Decimal("0.500"),
        )

    def test_revision_factor_must_be_positive(self):
        unit = MeasurementUnit.objects.get(code="g")
        with self.assertRaises(ValidationError):
            create_measurement_unit_revision(
                measurement_unit_id=unit.pk,
                name="Invalid",
                symbol="g",
                to_base_factor=Decimal("0"),
            )

    def test_dimension_cannot_have_two_base_unit_identities(self):
        dimension = MeasurementDimension.objects.get(code="MASS")
        with self.assertRaises(IntegrityError), transaction.atomic():
            MeasurementUnit.objects.create(
                dimension=dimension,
                code="kg2",
                is_base_unit=True,
                is_active=False,
            )

    def test_sale_unit_is_unique_per_measurement_unit(self):
        unit = MeasurementUnit.objects.get(code="kg")
        with self.assertRaises(IntegrityError), transaction.atomic():
            SaleUnit.objects.create(measurement_unit=unit)


class MeasurementPostgreSQLGuardTests(TestCase):
    @skipUnlessDBFeature("supports_transactions")
    def test_database_rejects_published_revision_queryset_update(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL trigger behavior is required.")
        revision = MeasurementUnit.objects.get(code="g").current_published_revision
        with self.assertRaises(DatabaseError), transaction.atomic():
            MeasurementUnitRevision.objects.filter(pk=revision.pk).update(
                to_base_factor=Decimal("0.5")
            )

    def test_database_rejects_published_revision_raw_sql_update_and_delete(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL trigger behavior is required.")
        revision = MeasurementUnit.objects.get(code="g").current_published_revision
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE measurement_measurementunitrevision SET to_base_factor = %s WHERE id = %s",
                    [Decimal("0.5"), revision.pk],
                )
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM measurement_measurementunitrevision WHERE id = %s",
                    [revision.pk],
                )

    def test_database_rejects_unit_identity_mutation(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL trigger behavior is required.")
        unit = MeasurementUnit.objects.get(code="g")
        with self.assertRaises(DatabaseError), transaction.atomic():
            MeasurementUnit.objects.filter(pk=unit.pk).update(code="gram")

    def test_sale_unit_measurement_identity_is_immutable(self):
        sale_unit = SaleUnit.objects.get(measurement_unit__code="g")
        kilogram = MeasurementUnit.objects.get(code="kg")
        with self.assertRaises(ValidationError):
            sale_unit.measurement_unit = kilogram
            sale_unit.save()
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL trigger behavior is required.")
        with self.assertRaises(DatabaseError), transaction.atomic():
            SaleUnit.objects.filter(pk=sale_unit.pk).update(measurement_unit=kilogram)

    def test_database_rejects_wrong_current_revision_owner(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL trigger behavior is required.")
        grams = MeasurementUnit.objects.get(code="g")
        kilogram_revision = MeasurementUnit.objects.get(code="kg").current_published_revision
        with self.assertRaises(DatabaseError), transaction.atomic():
            MeasurementUnit.objects.filter(pk=grams.pk).update(
                current_published_revision_id=kilogram_revision.pk
            )

    def test_database_rejects_current_pointer_regression(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL trigger behavior is required.")
        unit = MeasurementUnit.objects.get(code="g")
        first = unit.current_published_revision
        draft = create_measurement_unit_revision(
            measurement_unit_id=unit.pk,
            name="Gram revision 2",
            symbol="g",
            to_base_factor=Decimal("0.002"),
        )
        second = publish_measurement_unit_revision(revision_id=draft.pk)
        with self.assertRaises(DatabaseError), transaction.atomic():
            MeasurementUnit.objects.filter(pk=unit.pk).update(
                current_published_revision_id=first.pk
            )
        unit.refresh_from_db()
        self.assertEqual(unit.current_published_revision_id, second.pk)

    def test_database_rejects_pointer_to_draft_revision(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL trigger behavior is required.")
        unit = MeasurementUnit.objects.get(code="g")
        draft = create_measurement_unit_revision(
            measurement_unit_id=unit.pk,
            name="Unpublished gram",
            symbol="g",
            to_base_factor=Decimal("0.001"),
        )
        with self.assertRaises(DatabaseError), transaction.atomic():
            MeasurementUnit.objects.filter(pk=unit.pk).update(
                current_published_revision_id=draft.pk
            )

    def test_database_rejects_revision_counter_rewind(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL trigger behavior is required.")
        unit = MeasurementUnit.objects.get(code="g")
        create_measurement_unit_revision(
            measurement_unit_id=unit.pk,
            name="Gram revision 2",
            symbol="g",
            to_base_factor=Decimal("0.002"),
        )
        with self.assertRaises(DatabaseError), transaction.atomic():
            MeasurementUnit.objects.filter(pk=unit.pk).update(last_revision_number=1)

    def test_database_rejects_base_unit_factor_change(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL trigger behavior is required.")
        unit = MeasurementUnit.objects.get(code="kg")
        draft = create_measurement_unit_revision(
            measurement_unit_id=unit.pk,
            name="Kilogram draft",
            symbol="kg",
            to_base_factor=Decimal("1"),
        )
        with self.assertRaises(DatabaseError), transaction.atomic():
            MeasurementUnitRevision.objects.filter(pk=draft.pk).update(
                to_base_factor=Decimal("2")
            )

    def test_database_rejects_active_unit_without_current_revision(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL trigger behavior is required.")
        dimension = MeasurementDimension.objects.get(code="MASS")
        with self.assertRaises(DatabaseError), transaction.atomic():
            MeasurementUnit.objects.create(
                dimension=dimension,
                code="invalid-active",
                is_base_unit=False,
                is_active=True,
            )



class MeasurementBaseUnitConcurrencyTests(TransactionTestCase):
    def test_concurrent_base_unit_designation_waits_then_rejects_duplicate(self):
        if connection.vendor != "postgresql":
            self.skipTest("Partial unique-index wait behavior requires PostgreSQL.")

        dimension = MeasurementDimension.objects.create(
            code="RACE", name="Concurrent base-unit test"
        )
        first_inserted = Event()
        release_first = Event()
        second_pid = Queue()
        outcomes = Queue()

        def first_worker():
            close_old_connections()
            try:
                with transaction.atomic():
                    MeasurementUnit.objects.create(
                        dimension=dimension,
                        code="race_first",
                        is_base_unit=True,
                        is_active=False,
                    )
                    first_inserted.set()
                    if not release_first.wait(timeout=15):
                        raise TimeoutError("Timed out releasing the first base-unit insert.")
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
                    raise TimeoutError("The first base-unit insert did not start.")
                try:
                    create_measurement_unit(
                        dimension_id=dimension.pk,
                        code="race_second",
                        name="Concurrent second base unit",
                        symbol="r2",
                        to_base_factor=Decimal("1"),
                        is_base_unit=True,
                    )
                except IntegrityError:
                    outcomes.put(("second_rejected", None))
                else:
                    outcomes.put(("second_created", None))
            except BaseException as exc:
                outcomes.put(("second_error", exc))
            finally:
                close_old_connections()

        first_thread = Thread(target=first_worker, name="measurement-base-first", daemon=True)
        second_thread = Thread(target=second_worker, name="measurement-base-second", daemon=True)
        first_thread.start()
        try:
            self.assertTrue(
                first_inserted.wait(timeout=10),
                "The first transaction did not insert its base-unit identity.",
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
                    and "measurement_measurementunit" in row[1]
                ):
                    waiting_on_unique_index = True
                    break
                time.sleep(0.05)

            self.assertTrue(
                waiting_on_unique_index,
                "The second base-unit insert did not wait on the conflicting unique-index entry.",
            )
        finally:
            release_first.set()

        first_thread.join(timeout=20)
        second_thread.join(timeout=20)
        self.assertFalse(first_thread.is_alive(), "First base-unit transaction did not finish.")
        self.assertFalse(second_thread.is_alive(), "Second base-unit transaction did not finish.")

        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertIn(("first_committed", None), results)
        self.assertIn(("second_rejected", None), results)
        self.assertEqual(
            MeasurementUnit.objects.filter(
                dimension=dimension, is_base_unit=True
            ).count(),
            1,
        )
