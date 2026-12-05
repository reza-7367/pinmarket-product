from decimal import Decimal

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone


PRE_SALE_UNIT_OWNERSHIP = [
    ("catalog", "0045_productvariant_commerce_saleunit"),
    ("commerce", "0002_saleunit"),
    ("measurement", "0003_base_unit_transition_guard"),
]


class SaleUnitOwnershipMigrationTests(TransactionTestCase):
    """Prove that populated Commerce SaleUnit references survive ownership transfer."""

    def test_forward_transfer_preserves_rows_and_variant_pins(self):
        if connection.vendor != "postgresql":
            self.skipTest("The ownership migration's integrity guards require PostgreSQL.")

        latest_targets = MigrationExecutor(connection).loader.graph.leaf_nodes()
        database = connection.alias

        try:
            MigrationExecutor(connection).migrate(PRE_SALE_UNIT_OWNERSHIP)
            old_apps = MigrationExecutor(connection).loader.project_state(
                PRE_SALE_UNIT_OWNERSHIP
            ).apps

            MeasurementDimension = old_apps.get_model("measurement", "MeasurementDimension")
            MeasurementUnit = old_apps.get_model("measurement", "MeasurementUnit")
            MeasurementUnitRevision = old_apps.get_model(
                "measurement", "MeasurementUnitRevision"
            )
            MeasurementSaleUnit = old_apps.get_model("measurement", "SaleUnit")
            CommerceSaleUnit = old_apps.get_model("commerce", "SaleUnit")
            Category = old_apps.get_model("catalog", "Category")
            CategoryRevision = old_apps.get_model("catalog", "CategoryRevision")
            Product = old_apps.get_model("catalog", "Product")
            ProductRevision = old_apps.get_model("catalog", "ProductRevision")
            ProductVariant = old_apps.get_model("catalog", "ProductVariant")
            ProductVariantRevision = old_apps.get_model(
                "catalog", "ProductVariantRevision"
            )

            # The initial measurement migration seeds canonical dimensions and
            # units. Reuse those dimensions and use isolated unit codes so this
            # historical-state fixture never collides with the seeded registry.
            mass = MeasurementDimension.objects.using(database).get(code="MASS")
            volume = MeasurementDimension.objects.using(database).get(code="VOLUME")
            unit_specs = (
                (mass, "mig_kg", "Kilogram", "kg", "1", False),
                (mass, "mig_g", "Gram", "g", "0.001", False),
                (volume, "mig_L", "Litre", "L", "1", False),
                (volume, "mig_mL", "Millilitre", "mL", "0.001", False),
            )
            units = {}
            fixture_rows = []
            for dimension, code, name, symbol, factor, is_base in unit_specs:
                # At this historical migration state, descriptive unit fields
                # live on MeasurementUnitRevision, not MeasurementUnit. Units must
                # start inactive until their first revision is published because
                # the database guard requires an active unit to have a current pin.
                unit = MeasurementUnit.objects.using(database).create(
                    dimension_id=dimension.pk,
                    code=code,
                    is_base_unit=is_base,
                    is_active=False,
                )
                revision = MeasurementUnitRevision.objects.using(database).create(
                    measurement_unit_id=unit.pk,
                    revision_number=1,
                    name=name,
                    symbol=symbol,
                    to_base_factor=Decimal(factor),
                    status="DRAFT",
                    published_at=None,
                )
                MeasurementUnitRevision.objects.using(database).filter(
                    pk=revision.pk
                ).update(status="PUBLISHED", published_at=timezone.now())
                MeasurementUnit.objects.using(database).filter(pk=unit.pk).update(
                    is_active=True
                )
                sale_unit = MeasurementSaleUnit.objects.using(database).create(
                    measurement_unit_id=unit.pk,
                    is_active=True,
                )
                commerce_sale_unit = CommerceSaleUnit.objects.using(database).create(
                    pk=sale_unit.pk,
                    measurement_unit_id=unit.pk,
                    is_active=(code != "mig_mL"),
                )
                fixture_rows.append(
                    (commerce_sale_unit.pk, commerce_sale_unit.measurement_unit_id,
                     commerce_sale_unit.is_active)
                )
                units[code] = unit

            source_rows = list(
                CommerceSaleUnit.objects.using(database)
                .order_by("pk")
                .values_list("pk", "measurement_unit_id", "is_active")
            )
            # The canonical registry already contains seeded Commerce SaleUnits;
            # assert our four fixture rows are present without assuming the table
            # was empty before this test.
            self.assertGreaterEqual(len(source_rows), len(fixture_rows))
            self.assertTrue(set(fixture_rows).issubset(set(source_rows)))

            unit = MeasurementUnit.objects.using(database).get(pk=units["mig_g"].pk)
            measurement_sale_unit = MeasurementSaleUnit.objects.using(database).get(
                measurement_unit_id=unit.pk
            )
            commerce_sale_unit = CommerceSaleUnit.objects.using(database).get(
                measurement_unit_id=unit.pk
            )
            self.assertEqual(measurement_sale_unit.pk, commerce_sale_unit.pk)
            self.assertIsNotNone(unit.current_published_revision_id)
            category = Category.objects.using(database).create()
            category_revision = CategoryRevision.objects.using(database).create(
                category_id=category.pk,
                revision_number=1,
                name="SaleUnit migration test category",
            )
            product = Product.objects.using(database).create(category_id=category.pk)
            product_revision = ProductRevision.objects.using(database).create(
                product_id=product.pk,
                category_revision_id=category_revision.pk,
                revision_number=1,
                name="SaleUnit migration test product",
            )
            variant = ProductVariant.objects.using(database).create(
                product_id=product.pk,
                sale_unit_id=commerce_sale_unit.pk,
            )
            variant_revision = ProductVariantRevision.objects.using(database).create(
                product_variant_id=variant.pk,
                product_revision_id=product_revision.pk,
                sale_unit_id=measurement_sale_unit.pk,
                sale_unit_revision_id=unit.current_published_revision_id,
                sale_unit_revision_source="BACKFILLED_CURRENT_STATE",
                revision_number=1,
                minimum_quantity=Decimal("1"),
                sale_increment=Decimal("1"),
            )

            variant_snapshot = (variant.pk, variant.sale_unit_id)
            revision_snapshot = (
                variant_revision.pk,
                variant_revision.sale_unit_id,
                variant_revision.sale_unit_revision_id,
                variant_revision.sale_unit_revision_source,
            )

            MigrationExecutor(connection).migrate(latest_targets)
            current_apps = MigrationExecutor(connection).loader.project_state(
                latest_targets
            ).apps
            CatalogSaleUnit = current_apps.get_model("catalog", "SaleUnit")
            CurrentProductVariant = current_apps.get_model("catalog", "ProductVariant")
            CurrentVariantRevision = current_apps.get_model(
                "catalog", "ProductVariantRevision"
            )
            MeasurementUnitRevision = current_apps.get_model(
                "measurement", "MeasurementUnitRevision"
            )

            target_rows = list(
                CatalogSaleUnit.objects.using(database)
                .order_by("pk")
                .values_list("pk", "measurement_unit_id", "is_active")
            )
            self.assertEqual(target_rows, source_rows)

            migrated_variant = CurrentProductVariant.objects.using(database).get(
                pk=variant_snapshot[0]
            )
            self.assertEqual(migrated_variant.sale_unit_id, variant_snapshot[1])
            self.assertTrue(
                CatalogSaleUnit.objects.using(database).filter(
                    pk=migrated_variant.sale_unit_id
                ).exists()
            )

            migrated_revision = CurrentVariantRevision.objects.using(database).get(
                pk=revision_snapshot[0]
            )
            self.assertEqual(
                (
                    migrated_revision.pk,
                    migrated_revision.sale_unit_id,
                    migrated_revision.sale_unit_revision_id,
                    migrated_revision.sale_unit_revision_source,
                ),
                revision_snapshot,
            )
            migrated_sale_unit = CatalogSaleUnit.objects.using(database).get(
                pk=migrated_revision.sale_unit_id
            )
            pinned_revision = MeasurementUnitRevision.objects.using(database).get(
                pk=migrated_revision.sale_unit_revision_id
            )
            self.assertEqual(
                pinned_revision.measurement_unit_id,
                migrated_sale_unit.measurement_unit_id,
            )
            self.assertEqual(pinned_revision.status, "PUBLISHED")

            # Exercise the reverse ownership path as well: legacy Commerce and
            # Measurement tables must be restored with their original identities,
            # active flags, and ProductVariant references.
            MigrationExecutor(connection).migrate(PRE_SALE_UNIT_OWNERSHIP)
            rollback_apps = MigrationExecutor(connection).loader.project_state(
                PRE_SALE_UNIT_OWNERSHIP
            ).apps
            RestoredCommerceSaleUnit = rollback_apps.get_model("commerce", "SaleUnit")
            RestoredMeasurementSaleUnit = rollback_apps.get_model("measurement", "SaleUnit")
            RestoredProductVariant = rollback_apps.get_model("catalog", "ProductVariant")
            RestoredVariantRevision = rollback_apps.get_model(
                "catalog", "ProductVariantRevision"
            )

            restored_commerce_rows = list(
                RestoredCommerceSaleUnit.objects.using(database)
                .order_by("pk")
                .values_list("pk", "measurement_unit_id", "is_active")
            )
            restored_measurement_rows = list(
                RestoredMeasurementSaleUnit.objects.using(database)
                .order_by("pk")
                .values_list("pk", "measurement_unit_id", "is_active")
            )
            self.assertEqual(restored_commerce_rows, source_rows)
            self.assertEqual(restored_measurement_rows, source_rows)

            restored_variant = RestoredProductVariant.objects.using(database).get(
                pk=variant_snapshot[0]
            )
            self.assertEqual(restored_variant.sale_unit_id, variant_snapshot[1])
            restored_revision = RestoredVariantRevision.objects.using(database).get(
                pk=revision_snapshot[0]
            )
            self.assertEqual(
                (
                    restored_revision.pk,
                    restored_revision.sale_unit_id,
                    restored_revision.sale_unit_revision_id,
                    restored_revision.sale_unit_revision_source,
                ),
                revision_snapshot,
            )
        finally:
            # Keep the test database at its original migration leaf even on assertion failure.
            MigrationExecutor(connection).migrate(latest_targets)
