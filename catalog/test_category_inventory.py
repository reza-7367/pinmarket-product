from types import SimpleNamespace
from unittest.mock import patch
from io import StringIO
import csv
import json

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import SimpleTestCase, TransactionTestCase, skipUnlessDBFeature

from catalog.models import Category, Product
from catalog.management.commands.inventory_product_categories import (
    analyze_category_hierarchy,
    classify_product,
)


def revision(
    revision_id,
    product_id,
    category_id,
    status="PUBLISHED",
    category_status="PUBLISHED",
    category_current_id=None,
    category_current_status="PUBLISHED",
    category_current_revision_id=None,
):
    category = SimpleNamespace(pk=category_id)
    category.current_published_revision = (
        SimpleNamespace(
            pk=revision_id + 1000 if category_current_revision_id is None else category_current_revision_id,
            category_id=category_id if category_current_id is None else category_current_id,
            status=category_current_status,
        )
        if category_current_status is not None
        else None
    )
    category_revision = SimpleNamespace(
        pk=revision_id + 1000,
        category_id=category_id,
        status=category_status,
        category=category,
    )
    return SimpleNamespace(
        pk=revision_id,
        product_id=product_id,
        status=status,
        category_revision=category_revision,
    )


class ProductCategoryHierarchyAnalysisTests(SimpleTestCase):
    def test_leafness_uses_parent_category_identity_not_exact_revision_id(self):
        parent = SimpleNamespace(
            pk=3,
            has_published_revision=True,
            current_published_revision=SimpleNamespace(
                category_id=3,
                status="PUBLISHED",
                parent_revision_id=None,
                parent_revision=None,
            ),
        )
        child = SimpleNamespace(
            pk=4,
            has_published_revision=True,
            current_published_revision=SimpleNamespace(
                category_id=4,
                status="PUBLISHED",
                parent_revision_id=99,
                parent_revision=SimpleNamespace(
                    pk=99,
                    category_id=3,
                    status="PUBLISHED",
                ),
            ),
        )
        result = analyze_category_hierarchy([parent, child])
        self.assertTrue(result["integrity_valid"])
        self.assertEqual(result["current_parent_category_ids"], {3})
        self.assertEqual(result["category_count"], 2)
        self.assertEqual(result["malformed_category_reasons"], [])

    def test_published_category_without_current_pointer_is_malformed(self):
        category = SimpleNamespace(
            pk=8,
            has_published_revision=True,
            current_published_revision=None,
        )
        result = analyze_category_hierarchy([category])
        self.assertFalse(result["integrity_valid"])
        self.assertEqual(result["malformed_category_ids"], [8])
        self.assertEqual(result["malformed_category_reasons"], [{"category_id": 8, "reasons": ["PUBLISHED_REVISIONS_WITHOUT_CURRENT_POINTER"]}])

    def test_unpublished_parent_revision_is_malformed(self):
        category = SimpleNamespace(
            pk=9,
            has_published_revision=True,
            current_published_revision=SimpleNamespace(
                category_id=9,
                status="PUBLISHED",
                parent_revision_id=101,
                parent_revision=SimpleNamespace(
                    pk=101,
                    category_id=3,
                    status="DRAFT",
                ),
            ),
        )
        result = analyze_category_hierarchy([category])
        self.assertFalse(result["integrity_valid"])
        self.assertEqual(result["malformed_category_ids"], [9])

    def test_current_hierarchy_cycle_is_detected_and_all_cycle_nodes_are_malformed(self):
        first = SimpleNamespace(pk=21, has_published_revision=True)
        second = SimpleNamespace(pk=22, has_published_revision=True)
        first.current_published_revision = SimpleNamespace(
            category_id=21, status="PUBLISHED", parent_revision_id=202,
            parent_revision=SimpleNamespace(category_id=22, status="PUBLISHED"),
        )
        second.current_published_revision = SimpleNamespace(
            category_id=22, status="PUBLISHED", parent_revision_id=201,
            parent_revision=SimpleNamespace(category_id=21, status="PUBLISHED"),
        )
        result = analyze_category_hierarchy([first, second])
        self.assertFalse(result["integrity_valid"])
        self.assertEqual(result["malformed_category_ids"], [21, 22])
        self.assertEqual(
            result["malformed_category_reasons"],
            [
                {"category_id": 21, "reasons": ["CURRENT_HIERARCHY_CYCLE"]},
                {"category_id": 22, "reasons": ["CURRENT_HIERARCHY_CYCLE"]},
            ],
        )

    def test_draft_only_category_without_current_pointer_is_not_malformed(self):
        category = SimpleNamespace(
            pk=10,
            has_published_revision=False,
            current_published_revision=None,
        )
        result = analyze_category_hierarchy([category])
        self.assertTrue(result["integrity_valid"])
        self.assertEqual(result["malformed_category_ids"], [])


class ProductCategoryInventoryClassificationTests(SimpleTestCase):
    def test_valid_current_published_pointer_is_class_a(self):
        current = revision(11, 7, 3)
        result = classify_product(product_id=7, current_revision=current, revisions=[current])
        self.assertEqual(result["classification"], "A")
        self.assertEqual(result["candidate_category_id"], 3)

    def test_no_pointer_and_one_category_across_all_revisions_is_class_b(self):
        revisions = [revision(11, 7, 3, status="DRAFT"), revision(12, 7, 3)]
        result = classify_product(product_id=7, current_revision=None, revisions=revisions)
        self.assertEqual(result["classification"], "B")
        self.assertEqual(result["candidate_category_id"], 3)

    def test_exact_category_revision_pin_drift_is_reported_without_rejecting_identity(self):
        pinned = revision(
            11, 7, 3, category_current_revision_id=9999
        )
        result = classify_product(
            product_id=7, current_revision=pinned, revisions=[pinned]
        )
        self.assertEqual(result["classification"], "A")
        self.assertEqual(result["candidate_category_id"], 3)
        self.assertEqual(result["pinned_category_revision_ids"], [1011])
        self.assertEqual(result["stale_or_noncurrent_category_revision_ids"], [1011])
        self.assertEqual(result["category_revision_version_mismatch_count"], 1)
        self.assertTrue(result["backfill_eligible"])

    def test_class_b_reports_old_published_category_revision_pin(self):
        old_published_revisions = [
            revision(11, 7, 3, category_current_revision_id=9999),
            revision(12, 7, 3, category_current_revision_id=9999),
        ]
        result = classify_product(
            product_id=7, current_revision=None, revisions=old_published_revisions
        )
        self.assertEqual(result["classification"], "B")
        self.assertEqual(result["candidate_category_id"], 3)
        self.assertEqual(
            result["stale_or_noncurrent_category_revision_ids"], [1011, 1012]
        )
        self.assertEqual(result["category_revision_version_mismatch_count"], 2)
        self.assertTrue(result["backfill_eligible"])

    def test_no_pointer_and_multiple_categories_is_class_c(self):
        revisions = [revision(11, 7, 3), revision(12, 7, 4)]
        result = classify_product(product_id=7, current_revision=None, revisions=revisions)
        self.assertEqual(result["classification"], "C")
        self.assertIsNone(result["candidate_category_id"])

    def test_current_pointer_remains_authoritative_but_revision_disagreement_is_reported(self):
        current = revision(11, 7, 3)
        historical = revision(12, 7, 4, status="DRAFT")
        result = classify_product(
            product_id=7,
            current_revision=current,
            revisions=[current, historical],
        )
        self.assertEqual(result["classification"], "A")
        self.assertEqual(result["candidate_category_id"], 3)
        self.assertTrue(result["revision_category_disagreement"])
        self.assertTrue(result["revision_category_disagrees_with_authoritative_candidate"])
        self.assertTrue(result["backfill_eligible"])

    def test_parent_revision_integrity_anomaly_blocks_backfill_but_preserves_candidate(self):
        current = revision(11, 7, 3)
        result = classify_product(
            product_id=7,
            current_revision=current,
            revisions=[current],
            backfill_block_reasons=["PRODUCT_VARIANT_REVISION_PARENT_MISMATCH"],
        )
        self.assertEqual(result["classification"], "A")
        self.assertEqual(result["candidate_category_id"], 3)
        self.assertEqual(
            result["backfill_block_reasons"],
            ["PRODUCT_VARIANT_REVISION_PARENT_MISMATCH"],
        )
        self.assertFalse(result["backfill_eligible"])

    def test_candidate_category_that_is_a_current_parent_is_not_backfill_eligible(self):
        current = revision(11, 7, 3)
        hierarchy = {
            "integrity_valid": True,
            "malformed_category_ids": [],
            "current_parent_category_ids": {3},
            "category_count": 2,
        }
        result = classify_product(
            product_id=7,
            current_revision=current,
            revisions=[current],
            hierarchy=hierarchy,
        )
        self.assertEqual(result["classification"], "A")
        self.assertFalse(result["candidate_category_is_current_leaf"])
        self.assertFalse(result["backfill_eligible"])

    def test_malformed_category_hierarchy_fails_backfill_closed(self):
        current = revision(11, 7, 3)
        hierarchy = {
            "integrity_valid": False,
            "malformed_category_ids": [99],
            "current_parent_category_ids": set(),
            "category_count": 4,
        }
        result = classify_product(
            product_id=7,
            current_revision=current,
            revisions=[current],
            hierarchy=hierarchy,
        )
        self.assertEqual(result["classification"], "A")
        self.assertFalse(result["category_hierarchy_integrity_valid"])
        self.assertIsNone(result["candidate_category_is_current_leaf"])
        self.assertFalse(result["backfill_eligible"])

    def test_leaf_status_is_unknown_when_candidate_is_missing(self):
        result = classify_product(
            product_id=7, current_revision=None, revisions=[],
            hierarchy={
                "integrity_valid": False, "malformed_category_ids": [99],
                "malformed_category_reasons": [], "current_parent_category_ids": set(),
                "category_count": 1,
            },
        )
        self.assertIsNone(result["candidate_category_is_current_leaf"])
        self.assertFalse(result["backfill_eligible"])

    def test_draft_revision_category_disagreement_is_visible_without_changing_class_b(self):
        revisions = [
            revision(11, 7, 3, status="DRAFT"),
            revision(12, 7, 3, status="DRAFT"),
        ]
        result = classify_product(product_id=7, current_revision=None, revisions=revisions)
        self.assertEqual(result["classification"], "B")
        self.assertFalse(result["revision_category_disagreement"])
        self.assertTrue(result["backfill_eligible"])

    def test_no_revision_evidence_is_class_c(self):
        result = classify_product(product_id=7, current_revision=None, revisions=[])
        self.assertEqual(result["classification"], "C")
        self.assertEqual(result["reason"], "NO_PRODUCT_REVISION_EVIDENCE")

    def test_invalid_pointer_is_quarantined_even_if_revisions_agree(self):
        invalid = revision(11, 99, 3)
        result = classify_product(product_id=7, current_revision=invalid, revisions=[invalid])
        self.assertEqual(result["classification"], "C")
        self.assertEqual(result["reason"], "INVALID_CURRENT_PUBLISHED_REVISION_POINTER")

    def test_unpublished_category_revision_invalidates_current_pointer(self):
        current = revision(11, 7, 3, category_status="DRAFT")
        result = classify_product(product_id=7, current_revision=current, revisions=[current])
        self.assertEqual(result["classification"], "C")

    def test_class_b_rejects_invalid_category_revision_status(self):
        revisions = [revision(11, 7, 3, category_status="INVALID")]
        result = classify_product(product_id=7, current_revision=None, revisions=revisions)
        self.assertEqual(result["classification"], "C")
        self.assertEqual(result["reason"], "INVALID_PRODUCT_OR_CATEGORY_REVISION_EVIDENCE")

    def test_class_b_rejects_category_without_current_published_revision(self):
        revisions = [
            revision(11, 7, 3, category_current_status=None),
            revision(12, 7, 3),
        ]
        result = classify_product(product_id=7, current_revision=None, revisions=revisions)
        self.assertEqual(result["classification"], "C")

    def test_class_b_rejects_category_current_pointer_for_another_category(self):
        revisions = [revision(11, 7, 3, category_current_id=999)]
        result = classify_product(product_id=7, current_revision=None, revisions=revisions)
        self.assertEqual(result["classification"], "C")

    def test_class_b_rejects_revision_owned_by_another_product(self):
        revisions = [revision(11, 999, 3)]
        result = classify_product(product_id=7, current_revision=None, revisions=revisions)
        self.assertEqual(result["classification"], "C")


class ProductCategoryInventoryCommandSafetyTests(SimpleTestCase):
    def test_command_refuses_non_postgresql_database(self):
        fake_connection = SimpleNamespace(vendor="sqlite", in_atomic_block=False)
        with patch(
            "catalog.management.commands.inventory_product_categories.connections",
            {"default": fake_connection},
        ):
            with self.assertRaises(CommandError):
                call_command("inventory_product_categories")


@skipUnlessDBFeature("supports_transactions")
class ProductCategoryInventoryPostgreSQLIntegrationTests(TransactionTestCase):
    def test_command_reads_product_in_read_only_transaction(self):
        if connection.vendor != "postgresql":
            self.skipTest("The inventory command is PostgreSQL-only.")

        product = Product.objects.create(category=Category.objects.create())
        statements = []
        output = StringIO()

        def capture_sql(execute, sql, params, many, context):
            statements.append(sql.strip())
            return execute(sql, params, many, context)

        with connection.execute_wrapper(capture_sql):
            call_command("inventory_product_categories", stdout=output)

        payload = json.loads(output.getvalue())
        self.assertEqual(payload["summary"]["total_products"], 1)
        self.assertEqual(payload["summary"]["class_c"], 1)
        self.assertEqual(payload["products"][0]["product_id"], product.pk)
        self.assertEqual(payload["products"][0]["reason"], "NO_PRODUCT_REVISION_EVIDENCE")
        self.assertTrue(payload["summary"]["category_hierarchy_integrity_valid"])
        self.assertEqual(payload["summary"]["category_count"], 1)
        self.assertEqual(payload["summary"]["backfill_eligible"], 0)
        self.assertTrue(statements)
        self.assertEqual(statements[0].upper(), "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")

        csv_output = StringIO()
        call_command("inventory_product_categories", format="csv", stdout=csv_output)
        csv_rows = list(csv.DictReader(StringIO(csv_output.getvalue())))
        self.assertEqual(json.loads(csv_rows[0]["malformed_category_ids"]), [])
        self.assertEqual(json.loads(csv_rows[1]["revision_category_ids"]), [])
        self.assertEqual(json.loads(csv_rows[1]["pinned_category_revision_ids"]), [])
        self.assertEqual(
            json.loads(csv_rows[1]["stale_or_noncurrent_category_revision_ids"]), []
        )
        self.assertEqual(csv_rows[1]["category_revision_version_mismatch_count"], "0")
        self.assertEqual(json.loads(csv_rows[1]["evidence"]), [])
        relationship_integrity = json.loads(
            csv_rows[0]["product_revision_relationship_integrity"]
        )
        self.assertTrue(relationship_integrity["integrity_valid"])
        self.assertEqual(relationship_integrity["affected_products"], [])

        # The command is diagnostic only: the source row remains present and unchanged.
        self.assertTrue(Product.objects.filter(pk=product.pk).exists())
