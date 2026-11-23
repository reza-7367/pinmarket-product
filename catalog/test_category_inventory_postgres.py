import json
from io import StringIO

from django.core.management import call_command
from django.db import connection
from django.test import TransactionTestCase, skipUnlessDBFeature

from measurement.models import MeasurementDimension, SaleUnit
from measurement.services import create_measurement_unit

from catalog.models import Product
from catalog.services.revisions import (
    create_category,
    create_category_revision,
    create_product,
    create_product_revision,
    create_product_variant,
    create_product_variant_revision,
)
from catalog.test_helpers import (
    _fixture_governance_actors,
    publish_revision_for_test,
    publish_revisions_for_test,
)


@skipUnlessDBFeature("supports_transactions")
class ProductCategoryInventoryPostgreSQLEvidenceTests(TransactionTestCase):
    """Exercise A/B/C classification through real PostgreSQL ORM relations."""

    reset_sequences = True

    def test_inventory_classifies_real_published_draft_and_missing_evidence(self):
        if connection.vendor != "postgresql":
            self.skipTest("The inventory command and this integration test require PostgreSQL.")

        _, _, administrator = _fixture_governance_actors()

        # TransactionTestCase flushes migration-seeded rows between tests.
        # Build this test's required measurement unit explicitly so it is
        # independent of execution order and unrelated test fixtures.
        count_dimension = MeasurementDimension.objects.create(
            code="COUNT",
            name="شمارش",
        )
        measurement_unit = create_measurement_unit(
            dimension_id=count_dimension.pk,
            code="inv-ea",
            name="عدد",
            symbol="ea",
            to_base_factor="1",
            is_base_unit=True,
        )
        sale_unit = SaleUnit.objects.create(measurement_unit=measurement_unit)

        category = create_category(actor=administrator)
        category_revision = create_category_revision(
            category_id=category.pk,
            name="Inventory integration category",
            actor=administrator,
        )
        publish_revision_for_test(category_revision)

        # Publish a newer CategoryRevision while retaining the older immutable
        # pin. Product classification is by Category identity; version drift
        # must be visible in the report, not silently rewritten.
        current_category_revision = create_category_revision(
            category_id=category.pk,
            name="Inventory current category version",
            actor=administrator,
        )
        publish_revision_for_test(current_category_revision)

        # A: a valid current published ProductRevision is authoritative.
        product_a = create_product(category_id=category.pk, actor=administrator)
        revision_a = create_product_revision(
            product_id=product_a.pk,
            category_revision_id=category_revision.pk,
            name="Class A product",
            actor=administrator,
        )
        variant = create_product_variant(
            product_id=product_a.pk,
            sale_unit_id=sale_unit.pk,
            actor=administrator,
        )
        variant_revision = create_product_variant_revision(
            product_variant_id=variant.pk,
            product_revision_id=revision_a.pk,
            minimum_quantity="1",
            sale_increment="1",
            actor=administrator,
        )
        publish_revisions_for_test([revision_a, variant_revision])

        # B: no current Product pointer, but every revision identifies the
        # same valid Category identity. Draft evidence is not discarded.
        product_b = create_product(category_id=category.pk, actor=administrator)
        create_product_revision(
            product_id=product_b.pk,
            category_revision_id=category_revision.pk,
            name="Class B product",
            actor=administrator,
        )

        # C: no revision evidence exists, so no category may be guessed.
        product_c = create_product(category_id=category.pk, actor=administrator)

        output = StringIO()
        call_command("inventory_product_categories", stdout=output)
        payload = json.loads(output.getvalue())

        self.assertEqual(payload["schema_version"], 4)
        self.assertEqual(payload["summary"]["total_products"], 3)
        self.assertEqual(payload["summary"]["class_a"], 1)
        self.assertEqual(payload["summary"]["class_b"], 1)
        self.assertEqual(payload["summary"]["class_c"], 1)
        self.assertEqual(payload["summary"]["backfill_eligible"], 2)
        self.assertTrue(payload["summary"]["category_hierarchy_integrity_valid"])
        relationship_integrity = payload["summary"]["product_revision_relationship_integrity"]
        self.assertTrue(relationship_integrity["integrity_valid"])
        self.assertEqual(relationship_integrity["product_model_revision_parent_mismatches"], [])
        self.assertEqual(relationship_integrity["product_variant_revision_parent_mismatches"], [])
        self.assertEqual(relationship_integrity["variant_package_revision_chain_mismatches"], [])
        self.assertEqual(relationship_integrity["affected_products"], [])

        rows = {row["product_id"]: row for row in payload["products"]}
        self.assertEqual(rows[product_a.pk]["classification"], "A")
        self.assertEqual(rows[product_a.pk]["backfill_block_reasons"], [])
        self.assertEqual(
            rows[product_a.pk]["candidate_category_id"], category.pk
        )
        self.assertEqual(
            rows[product_a.pk]["stale_or_noncurrent_category_revision_ids"],
            [category_revision.pk],
        )
        self.assertEqual(
            rows[product_a.pk]["category_revision_version_mismatch_count"], 1
        )
        self.assertEqual(rows[product_b.pk]["classification"], "B")
        self.assertEqual(
            rows[product_b.pk]["candidate_category_id"], category.pk
        )
        self.assertEqual(
            rows[product_b.pk]["stale_or_noncurrent_category_revision_ids"],
            [category_revision.pk],
        )
        self.assertEqual(rows[product_c.pk]["classification"], "C")
        self.assertIsNone(rows[product_c.pk]["candidate_category_id"])
        self.assertEqual(
            rows[product_c.pk]["reason"], "NO_PRODUCT_REVISION_EVIDENCE"
        )

        # The command is observational: it must not fill the missing pointer.
        product_a.refresh_from_db()
        product_b.refresh_from_db()
        product_c.refresh_from_db()
        self.assertEqual(product_a.current_published_revision_id, revision_a.pk)
        self.assertIsNone(product_b.current_published_revision_id)
        self.assertIsNone(product_c.current_published_revision_id)
