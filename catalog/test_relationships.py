from unittest.mock import patch
from catalog.test_helpers import ensure_test_sale_unit, publish_revision_for_test
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, close_old_connections, connection, connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from queue import Queue
from threading import Barrier, Event, Thread, current_thread
import time

from catalog.models import (
    Category, CategoryRevision, Product, ProductRevision, ProductModel, ProductVariant,
    ProductRelationship, ProductRelationshipRevision,
    CatalogRole, CatalogRoleAssignment, CatalogScope,
    CatalogReviewRequest, CatalogAuditEvent, CatalogOutboxEvent,
    catalog_assignment_write, catalog_scope_write,
)
from catalog.services import (
    create_product_relationship_revision,
    create_catalog_publication_group, publish_catalog_publication_group,
    submit_catalog_revision, start_catalog_review, decide_catalog_review,
    get_or_create_catalog_scope, grant_catalog_role, has_catalog_permission,
)
from catalog.services.revisions import (
    create_product_revision, create_product_model_revision,
    create_product_variant, create_product_variant_revision,
)
from measurement.models import MeasurementDimension
from catalog.models import SaleUnit
from measurement.services import create_measurement_unit


User = get_user_model()


class ProductRelationshipTests(TestCase):
    def setUp(self):
        self.editor = User.objects.create_user("09130000901", password="test-only")
        self.reviewer = User.objects.create_user("09130000902", password="test-only")
        self.publisher = User.objects.create_user("09130000903", password="test-only")
        self.category = Category.objects.create()
        self.category_revision = CategoryRevision.objects.create(
            category=self.category, revision_number=1, name="پایه",
        )
        self.measurement_dimension, _ = MeasurementDimension.objects.get_or_create(
            code="COUNT",
            defaults={"name": "شمارش"},
        )
        self.measurement_unit = create_measurement_unit(
            dimension_id=self.measurement_dimension.pk,
            code="PCS-REL",
            name="عدد رابطه",
            symbol="pcs",
            to_base_factor="1",
            is_base_unit=False,
            actor=self.editor,
        )
        self.sale_unit = SaleUnit.objects.create(measurement_unit=self.measurement_unit)

        with catalog_scope_write():
            scope = CatalogScope.objects.create(scope_type="GLOBAL")
        with catalog_assignment_write():
            CatalogRoleAssignment.objects.create(user=self.editor, role=CatalogRole.EDITOR, scope=scope)
            CatalogRoleAssignment.objects.create(user=self.reviewer, role=CatalogRole.REVIEWER, scope=scope)
            CatalogRoleAssignment.objects.create(user=self.publisher, role=CatalogRole.ADMIN, scope=scope)
        publish_revision_for_test(self.category_revision)

    def _product(self, name):
        product = Product.objects.create(category=self.category_revision.category, created_by=self.editor)
        revision = create_product_revision(
            product_id=product.pk, category_revision_id=self.category_revision.pk,
            name=name, actor=self.editor,
        )
        variant = create_product_variant(
            product_id=product.pk, sale_unit_id=self.sale_unit.pk, actor=self.editor,
        )
        variant_revision = create_product_variant_revision(
            product_variant_id=variant.pk,
            product_revision_id=revision.pk,
            minimum_quantity="1",
            sale_increment="1",
            actor=self.editor,
        )
        return product, revision, variant, variant_revision

    def _approved_request(self, revision):
        request = submit_catalog_revision(revision=revision, actor=self.editor, reason="بررسی تغییر")
        start_catalog_review(request_id=request.pk, actor=self.reviewer)
        decide_catalog_review(request_id=request.pk, reviewer=self.reviewer, decision="APPROVE")
        request.refresh_from_db()
        self.assertEqual(request.status, CatalogReviewRequest.Status.APPROVED)
        return request

    def _publish_products(self, products):
        requests = []
        for item in products:
            product, revision = item[:2]
            requests.append(self._approved_request(revision))
            if len(item) > 3 and item[3] is not None:
                requests.append(self._approved_request(item[3]))
        group = create_catalog_publication_group(
            actor=self.publisher, review_request_ids=[r.pk for r in requests],
        )
        publish_catalog_publication_group(group_id=group.pk, actor=self.publisher)
        for item in products:
            product, revision = item[:2]
            product.refresh_from_db()
            revision.refresh_from_db()
            self.assertEqual(product.current_published_revision_id, revision.pk)
            self.assertEqual(revision.status, "PUBLISHED")

    def test_relationship_revision_uses_exact_typed_product_endpoints(self):
        source = self._product("محصول الف")
        target = self._product("محصول ب")
        revision = create_product_relationship_revision(
            relationship_type=ProductRelationshipRevision.Type.REPLACEMENT,
            source_level="PRODUCT", source_identity_id=source[0].pk, source_revision_id=source[1].pk,
            target_level="PRODUCT", target_identity_id=target[0].pk, target_revision_id=target[1].pk,
            actor=self.editor, rationale="جایگزین رسمی",
        )
        self.assertEqual(revision.source_product_id, source[0].pk)
        self.assertEqual(revision.source_product_revision_id, source[1].pk)
        self.assertEqual(revision.target_product_id, target[0].pk)
        self.assertEqual(revision.target_product_revision_id, target[1].pk)
        self.assertEqual(revision.status, "DRAFT")

    def test_relationship_rejects_revision_from_another_identity(self):
        source = self._product("محصول الف")
        target = self._product("محصول ب")
        with self.assertRaises(ValidationError):
            create_product_relationship_revision(
                relationship_type="REPLACEMENT",
                source_level="PRODUCT", source_identity_id=source[0].pk, source_revision_id=target[1].pk,
                target_level="PRODUCT", target_identity_id=target[0].pk, target_revision_id=target[1].pk,
                actor=self.editor,
            )

    def test_relationship_rejects_self_reference(self):
        source = self._product("محصول خودارجاع")
        with self.assertRaises(ValidationError):
            create_product_relationship_revision(
                relationship_type="RELATED_TO",
                source_level="PRODUCT", source_identity_id=source[0].pk, source_revision_id=source[1].pk,
                target_level="PRODUCT", target_identity_id=source[0].pk, target_revision_id=source[1].pk,
                actor=self.editor,
            )

    def test_bidirectional_relationship_is_canonicalized(self):
        first = self._product("الف")
        second = self._product("ب")
        expected = sorted((first[0].pk, second[0].pk))[0]
        revision = create_product_relationship_revision(
            relationship_type="COMPATIBLE_WITH",
            source_level="PRODUCT", source_identity_id=second[0].pk, source_revision_id=second[1].pk,
            target_level="PRODUCT", target_identity_id=first[0].pk, target_revision_id=first[1].pk,
            actor=self.editor,
        )
        self.assertEqual(revision.source_product_id, expected)

    def test_bidirectional_relationship_with_multi_digit_ids_publishes_in_numeric_order(self):
        products = [self._product(f"محصول {index}") for index in range(10)]
        self._publish_products(products)
        lower_id = min((products[1], products[9]), key=lambda item: item[0].pk)
        higher_id = max((products[1], products[9]), key=lambda item: item[0].pk)
        revision = create_product_relationship_revision(
            relationship_type="COMPATIBLE_WITH",
            source_level="PRODUCT", source_identity_id=higher_id[0].pk, source_revision_id=higher_id[1].pk,
            target_level="PRODUCT", target_identity_id=lower_id[0].pk, target_revision_id=lower_id[1].pk,
            actor=self.editor,
        )
        self.assertEqual(revision.source_product_id, lower_id[0].pk)
        self.assertEqual(revision.target_product_id, higher_id[0].pk)
        self._publish_relationship(revision)
        self.assertEqual(revision.status, "PUBLISHED")

    def test_bidirectional_relationship_canonicalizes_mixed_endpoint_levels(self):
        product, product_revision, variant, variant_revision = self._product("محصول")
        # Publish the Product and its draft dependent Variant before creating the Model.
        self._publish_products([(product, product_revision, variant, variant_revision)])
        model = ProductModel.objects.create(product=product, created_by=self.editor)
        model_revision = create_product_model_revision(
            product_model_id=model.pk,
            product_revision_id=product_revision.pk,
            name="مدل",
            actor=self.editor,
        )
        # Publish the pinned Model revision before publishing the edge.
        model_request = self._approved_request(model_revision)
        model_group = create_catalog_publication_group(
            actor=self.publisher, review_request_ids=[model_request.pk],
        )
        publish_catalog_publication_group(group_id=model_group.pk, actor=self.publisher)

        revision = create_product_relationship_revision(
            relationship_type="RELATED_TO",
            source_level="PRODUCT", source_identity_id=product.pk, source_revision_id=product_revision.pk,
            target_level="MODEL", target_identity_id=model.pk, target_revision_id=model_revision.pk,
            actor=self.editor,
        )
        # Service ordering uses MODEL < PRODUCT; the database guard must agree.
        self.assertEqual(revision.source_product_model_id, model.pk)
        self.assertEqual(revision.target_product_id, product.pk)
        self._publish_relationship(revision)
        self.assertEqual(revision.status, "PUBLISHED")

    def test_relationship_participates_in_review_and_atomic_publication(self):
        source = self._product("محصول منتشرشده الف")
        target = self._product("محصول منتشرشده ب")
        self._publish_products([source, target])
        revision = create_product_relationship_revision(
            relationship_type="RELATED_TO",
            source_level="PRODUCT", source_identity_id=source[0].pk, source_revision_id=source[1].pk,
            target_level="PRODUCT", target_identity_id=target[0].pk, target_revision_id=target[1].pk,
            actor=self.editor,
        )
        request = self._approved_request(revision)
        group = create_catalog_publication_group(
            actor=self.publisher, review_request_ids=[request.pk],
        )
        publish_catalog_publication_group(group_id=group.pk, actor=self.publisher)
        revision.refresh_from_db()
        request.refresh_from_db()
        revision.relationship.refresh_from_db()
        self.assertEqual(revision.status, "PUBLISHED")
        self.assertEqual(revision.relationship.current_published_revision_id, revision.pk)
        self.assertEqual(request.status, CatalogReviewRequest.Status.PUBLISHED)
        self.assertTrue(CatalogAuditEvent.objects.filter(
            action="REVISION_PUBLISHED", entity_type="catalog.productrelationship",
            entity_id=revision.relationship_id, revision_type="catalog.productrelationshiprevision",
            revision_id=revision.pk,
        ).exists())
        self.assertTrue(CatalogOutboxEvent.objects.filter(
            event_type="catalog.revision.published.v1",
            aggregate_type="catalog.productrelationship",
            aggregate_id=revision.relationship_id,
        ).exists())

    def test_published_relationship_revision_is_immutable(self):
        source = self._product("الف")
        target = self._product("ب")
        self._publish_products([source, target])
        revision = create_product_relationship_revision(
            relationship_type="ACCESSORY_FOR",
            source_level="PRODUCT", source_identity_id=source[0].pk, source_revision_id=source[1].pk,
            target_level="PRODUCT", target_identity_id=target[0].pk, target_revision_id=target[1].pk,
            actor=self.editor,
        )
        request = self._approved_request(revision)
        group = create_catalog_publication_group(actor=self.publisher, review_request_ids=[request.pk])
        publish_catalog_publication_group(group_id=group.pk, actor=self.publisher)
        revision.refresh_from_db()
        revision.rationale = "تغییر پس از انتشار"
        with self.assertRaises(ValidationError):
            revision.save()

    def _publish_relationship(self, revision):
        request = self._approved_request(revision)
        group = create_catalog_publication_group(
            actor=self.publisher, review_request_ids=[request.pk],
        )
        publish_catalog_publication_group(group_id=group.pk, actor=self.publisher)
        revision.refresh_from_db()
        return revision

    def test_replacement_cycle_is_rejected_by_postgresql_guard(self):
        products = [self._product(name) for name in ("الف", "ب", "ج")]
        self._publish_products(products)
        first = create_product_relationship_revision(
            relationship_type="REPLACEMENT",
            source_level="PRODUCT", source_identity_id=products[0][0].pk, source_revision_id=products[0][1].pk,
            target_level="PRODUCT", target_identity_id=products[1][0].pk, target_revision_id=products[1][1].pk,
            actor=self.editor,
        )
        second = create_product_relationship_revision(
            relationship_type="REPLACEMENT",
            source_level="PRODUCT", source_identity_id=products[1][0].pk, source_revision_id=products[1][1].pk,
            target_level="PRODUCT", target_identity_id=products[2][0].pk, target_revision_id=products[2][1].pk,
            actor=self.editor,
        )
        self._publish_relationship(first)
        self._publish_relationship(second)
        third = create_product_relationship_revision(
            relationship_type="REPLACEMENT",
            source_level="PRODUCT", source_identity_id=products[2][0].pk, source_revision_id=products[2][1].pk,
            target_level="PRODUCT", target_identity_id=products[0][0].pk, target_revision_id=products[0][1].pk,
            actor=self.editor,
        )
        request = self._approved_request(third)
        group = create_catalog_publication_group(actor=self.publisher, review_request_ids=[request.pk])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                publish_catalog_publication_group(group_id=group.pk, actor=self.publisher)
        third.refresh_from_db()
        self.assertEqual(third.status, "DRAFT")

    def test_reverse_replacement_is_rejected_as_two_node_cycle(self):
        products = [self._product(name) for name in ("الف", "ب")]
        self._publish_products(products)
        forward = create_product_relationship_revision(
            relationship_type="REPLACEMENT",
            source_level="PRODUCT", source_identity_id=products[0][0].pk, source_revision_id=products[0][1].pk,
            target_level="PRODUCT", target_identity_id=products[1][0].pk, target_revision_id=products[1][1].pk,
            actor=self.editor,
        )
        self._publish_relationship(forward)
        reverse = create_product_relationship_revision(
            relationship_type="REPLACEMENT",
            source_level="PRODUCT", source_identity_id=products[1][0].pk, source_revision_id=products[1][1].pk,
            target_level="PRODUCT", target_identity_id=products[0][0].pk, target_revision_id=products[0][1].pk,
            actor=self.editor,
        )
        request = self._approved_request(reverse)
        group = create_catalog_publication_group(actor=self.publisher, review_request_ids=[request.pk])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                publish_catalog_publication_group(group_id=group.pk, actor=self.publisher)
        reverse.refresh_from_db()
        self.assertEqual(reverse.status, "DRAFT")

    def test_duplicate_directed_replacement_is_rejected(self):
        products = [self._product(name) for name in ("الف", "ب")]
        self._publish_products(products)
        first = create_product_relationship_revision(
            relationship_type="REPLACEMENT",
            source_level="PRODUCT", source_identity_id=products[0][0].pk, source_revision_id=products[0][1].pk,
            target_level="PRODUCT", target_identity_id=products[1][0].pk, target_revision_id=products[1][1].pk,
            actor=self.editor,
        )
        self._publish_relationship(first)
        duplicate = create_product_relationship_revision(
            relationship_type="REPLACEMENT",
            source_level="PRODUCT", source_identity_id=products[0][0].pk, source_revision_id=products[0][1].pk,
            target_level="PRODUCT", target_identity_id=products[1][0].pk, target_revision_id=products[1][1].pk,
            actor=self.editor,
        )
        request = self._approved_request(duplicate)
        group = create_catalog_publication_group(actor=self.publisher, review_request_ids=[request.pk])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                publish_catalog_publication_group(group_id=group.pk, actor=self.publisher)

    def test_duplicate_bidirectional_relationship_is_rejected(self):
        products = [self._product(name) for name in ("الف", "ب")]
        self._publish_products(products)
        first = create_product_relationship_revision(
            relationship_type="COMPATIBLE_WITH",
            source_level="PRODUCT", source_identity_id=products[0][0].pk, source_revision_id=products[0][1].pk,
            target_level="PRODUCT", target_identity_id=products[1][0].pk, target_revision_id=products[1][1].pk,
            actor=self.editor,
        )
        self._publish_relationship(first)
        duplicate = create_product_relationship_revision(
            relationship_type="COMPATIBLE_WITH",
            source_level="PRODUCT", source_identity_id=products[1][0].pk, source_revision_id=products[1][1].pk,
            target_level="PRODUCT", target_identity_id=products[0][0].pk, target_revision_id=products[0][1].pk,
            actor=self.editor,
        )
        request = self._approved_request(duplicate)
        group = create_catalog_publication_group(actor=self.publisher, review_request_ids=[request.pk])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                publish_catalog_publication_group(group_id=group.pk, actor=self.publisher)

    def test_compatible_with_graph_may_contain_cycles(self):
        products = [self._product(name) for name in ("الف", "ب", "ج")]
        self._publish_products(products)
        pairs = ((0, 1), (1, 2), (2, 0))
        revisions = [
            create_product_relationship_revision(
                relationship_type="COMPATIBLE_WITH",
                source_level="PRODUCT", source_identity_id=products[a][0].pk, source_revision_id=products[a][1].pk,
                target_level="PRODUCT", target_identity_id=products[b][0].pk, target_revision_id=products[b][1].pk,
                actor=self.editor,
            )
            for a, b in pairs
        ]
        requests = [self._approved_request(revision) for revision in revisions]
        group = create_catalog_publication_group(
            actor=self.publisher, review_request_ids=[request.pk for request in requests],
        )
        publish_catalog_publication_group(group_id=group.pk, actor=self.publisher)
        for revision in revisions:
            revision.refresh_from_db()
            self.assertEqual(revision.status, "PUBLISHED")

    def test_relationship_entity_scope_grants_only_that_relationship(self):
        source = self._product("الف")
        target = self._product("ب")
        revision = create_product_relationship_revision(
            relationship_type="RELATED_TO",
            source_level="PRODUCT", source_identity_id=source[0].pk, source_revision_id=source[1].pk,
            target_level="PRODUCT", target_identity_id=target[0].pk, target_revision_id=target[1].pk,
            actor=self.editor,
        )
        limited_user = User.objects.create_user("09130000904", password="test-only")
        scope, created = get_or_create_catalog_scope(
            actor=self.publisher, scope_type="ENTITY", target=revision.relationship,
        )
        self.assertTrue(created)
        grant_catalog_role(
            actor=self.publisher, user=limited_user, role=CatalogRole.EDITOR, scope=scope,
        )
        self.assertTrue(has_catalog_permission(
            limited_user, "catalog.submit_review", obj=revision,
        ))
        other = self._product("ج")
        other_relationship = create_product_relationship_revision(
            relationship_type="RELATED_TO",
            source_level="PRODUCT", source_identity_id=source[0].pk, source_revision_id=source[1].pk,
            target_level="PRODUCT", target_identity_id=other[0].pk, target_revision_id=other[1].pk,
            actor=self.editor,
        )
        self.assertFalse(has_catalog_permission(
            limited_user, "catalog.submit_review", obj=other_relationship,
        ))

    def test_database_rejects_cross_identity_revision_pin(self):
        source = self._product("مبدأ")
        target = self._product("مقصد")
        revision = create_product_relationship_revision(
            relationship_type="REPLACEMENT",
            source_level="PRODUCT", source_identity_id=source[0].pk, source_revision_id=source[1].pk,
            target_level="PRODUCT", target_identity_id=target[0].pk, target_revision_id=target[1].pk,
            actor=self.editor,
        )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                ProductRelationshipRevision.objects.filter(pk=revision.pk).update(
                    source_product_revision_id=target[1].pk,
                )

    def test_relationship_content_is_frozen_after_review_submission(self):
        source = self._product("الف")
        target = self._product("ب")
        revision = create_product_relationship_revision(
            relationship_type="RELATED_TO",
            source_level="PRODUCT", source_identity_id=source[0].pk, source_revision_id=source[1].pk,
            target_level="PRODUCT", target_identity_id=target[0].pk, target_revision_id=target[1].pk,
            actor=self.editor,
        )
        request = submit_catalog_revision(
            revision=revision, actor=self.editor, reason="ارسال برای بررسی",
        )
        self.assertEqual(request.status, CatalogReviewRequest.Status.SUBMITTED)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                ProductRelationshipRevision.objects.filter(pk=revision.pk).update(
                    rationale="دستکاری پس از ارسال",
                )

    def test_direct_database_publication_without_group_is_rejected(self):
        source = self._product("الف")
        target = self._product("ب")
        self._publish_products([source, target])
        revision = create_product_relationship_revision(
            relationship_type="RELATED_TO",
            source_level="PRODUCT", source_identity_id=source[0].pk, source_revision_id=source[1].pk,
            target_level="PRODUCT", target_identity_id=target[0].pk, target_revision_id=target[1].pk,
            actor=self.editor,
        )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                ProductRelationshipRevision.objects.filter(pk=revision.pk).update(
                    status="PUBLISHED", published_at=timezone.now(), published_by=self.publisher,
                )

    def test_database_rejects_publication_metadata_on_draft_insert(self):
        source = self._product("مبدأ")
        target = self._product("مقصد")
        revision = create_product_relationship_revision(
            relationship_type="RELATED_TO",
            source_level="PRODUCT", source_identity_id=source[0].pk, source_revision_id=source[1].pk,
            target_level="PRODUCT", target_identity_id=target[0].pk, target_revision_id=target[1].pk,
            actor=self.editor,
        )
        relationship = ProductRelationship.objects.create(created_by=self.editor)
        values = ProductRelationshipRevision.objects.filter(pk=revision.pk).values().get()
        values.pop("id")
        values.pop("created_at")
        values["relationship_id"] = relationship.pk
        values["published_by_id"] = self.publisher.pk

        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                ProductRelationshipRevision.objects.create(**values)

    def test_database_rejects_publication_metadata_on_draft_update(self):
        source = self._product("مبدأ")
        target = self._product("مقصد")
        revision = create_product_relationship_revision(
            relationship_type="RELATED_TO",
            source_level="PRODUCT", source_identity_id=source[0].pk, source_revision_id=source[1].pk,
            target_level="PRODUCT", target_identity_id=target[0].pk, target_revision_id=target[1].pk,
            actor=self.editor,
        )

        for metadata in (
            {"published_by": self.publisher},
            {"published_at": timezone.now()},
        ):
            with self.subTest(metadata=metadata):
                with self.assertRaises(DatabaseError):
                    with transaction.atomic():
                        ProductRelationshipRevision.objects.filter(pk=revision.pk).update(**metadata)

    def test_database_rejects_published_relationship_without_publisher(self):
        source = self._product("مبدأ")
        target = self._product("مقصد")
        self._publish_products([source, target])
        revision = create_product_relationship_revision(
            relationship_type="RELATED_TO",
            source_level="PRODUCT", source_identity_id=source[0].pk, source_revision_id=source[1].pk,
            target_level="PRODUCT", target_identity_id=target[0].pk, target_revision_id=target[1].pk,
            actor=self.editor,
        )
        request = self._approved_request(revision)
        group = create_catalog_publication_group(
            actor=self.publisher, review_request_ids=[request.pk],
        )

        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT set_config('pinmarket.catalog_publication_group_id', %s, true)",
                        [str(group.pk)],
                    )
                ProductRelationshipRevision.objects.filter(pk=revision.pk).update(
                    status="PUBLISHED",
                    published_at=timezone.now(),
                    published_by_id=None,
                )

    def test_all_three_catalog_endpoint_levels_are_supported(self):
        source_product, source_product_revision, _, _ = self._product("محصول مبدأ")
        target_product, target_product_revision, _, _ = self._product("محصول مقصد")

        source_model = ProductModel.objects.create(product=source_product, created_by=self.editor)
        source_model_revision = create_product_model_revision(
            product_model_id=source_model.pk, product_revision_id=source_product_revision.pk,
            name="مدل مبدأ", actor=self.editor,
        )
        target_model = ProductModel.objects.create(product=target_product, created_by=self.editor)
        target_model_revision = create_product_model_revision(
            product_model_id=target_model.pk, product_revision_id=target_product_revision.pk,
            name="مدل مقصد", actor=self.editor,
        )

        sale_unit = ensure_test_sale_unit()
        source_variant = create_product_variant(
            product_id=source_product.pk, sale_unit_id=sale_unit.pk,
            product_model_id=source_model.pk, actor=self.editor,
        )
        source_variant_revision = create_product_variant_revision(
            product_variant_id=source_variant.pk, product_revision_id=source_product_revision.pk,
            product_model_revision_id=source_model_revision.pk,
            minimum_quantity="1", sale_increment="1", actor=self.editor,
        )
        target_variant = create_product_variant(
            product_id=target_product.pk, sale_unit_id=sale_unit.pk,
            product_model_id=target_model.pk, actor=self.editor,
        )
        target_variant_revision = create_product_variant_revision(
            product_variant_id=target_variant.pk, product_revision_id=target_product_revision.pk,
            product_model_revision_id=target_model_revision.pk,
            minimum_quantity="1", sale_increment="1", actor=self.editor,
        )

        endpoints = {
            "PRODUCT": (source_product, source_product_revision, target_product, target_product_revision),
            "MODEL": (source_model, source_model_revision, target_model, target_model_revision),
            "VARIANT": (source_variant, source_variant_revision, target_variant, target_variant_revision),
        }
        for source_level in ("PRODUCT", "MODEL", "VARIANT"):
            for target_level in ("PRODUCT", "MODEL", "VARIANT"):
                source_identity, source_revision, target_identity, target_revision = endpoints[source_level]
                if target_level == "PRODUCT":
                    target_identity, target_revision = target_product, target_product_revision
                elif target_level == "MODEL":
                    target_identity, target_revision = target_model, target_model_revision
                else:
                    target_identity, target_revision = target_variant, target_variant_revision
                relation = create_product_relationship_revision(
                    relationship_type="REPLACEMENT",
                    source_level=source_level,
                    source_identity_id=source_identity.pk,
                    source_revision_id=source_revision.pk,
                    target_level=target_level,
                    target_identity_id=target_identity.pk,
                    target_revision_id=target_revision.pk,
                    actor=self.editor,
                )
                self.assertEqual(relation.status, "DRAFT")

    def test_relationship_cannot_publish_against_a_stale_endpoint_revision(self):
        source = self._product("محصول مبدأ")
        target = self._product("محصول مقصد")
        self._publish_products([source, target])
        relationship_revision = create_product_relationship_revision(
            relationship_type="RELATED_TO",
            source_level="PRODUCT", source_identity_id=source[0].pk, source_revision_id=source[1].pk,
            target_level="PRODUCT", target_identity_id=target[0].pk, target_revision_id=target[1].pk,
            actor=self.editor,
        )
        next_source_revision = create_product_revision(
            product_id=source[0].pk,
            category_revision_id=self.category_revision.pk,
            name="محصول مبدأ نسخه دوم",
            actor=self.editor,
        )
        next_variant_revision = create_product_variant_revision(
            product_variant_id=source[2].pk,
            product_revision_id=next_source_revision.pk,
            minimum_quantity="1",
            sale_increment="1",
            actor=self.editor,
        )
        self._publish_products([
            (source[0], next_source_revision, source[2], next_variant_revision),
        ])
        request = self._approved_request(relationship_revision)
        with self.assertRaises(ValidationError):
            create_catalog_publication_group(
                actor=self.publisher, review_request_ids=[request.pk],
            )

    def test_database_rejects_missing_or_multiple_typed_endpoint_pairs(self):
        source = self._product("محصول")
        model = ProductModel.objects.create(product=source[0], created_by=self.editor)
        model_revision = create_product_model_revision(
            product_model_id=model.pk, product_revision_id=source[1].pk,
            name="مدل", actor=self.editor,
        )
        relationship = ProductRelationship.objects.create(created_by=self.editor)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ProductRelationshipRevision.objects.create(
                    relationship=relationship,
                    relationship_type="RELATED_TO",
                    revision_number=1,
                )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ProductRelationshipRevision.objects.create(
                    relationship=relationship,
                    relationship_type="RELATED_TO",
                    revision_number=1,
                    source_product=source[0],
                    source_product_revision=source[1],
                    source_product_model=model,
                    source_product_model_revision=model_revision,
                    target_product=source[0],
                    target_product_revision=source[1],
                )


class ProductRelationshipConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.editor = User.objects.create_user("09130000911", password="test-only")
        self.reviewer = User.objects.create_user("09130000912", password="test-only")
        self.publisher = User.objects.create_user("09130000913", password="test-only")
        category = Category.objects.create()
        category_revision = CategoryRevision.objects.create(
            category=category, revision_number=1, name="پایه",
        )
        # TransactionTestCase flushes migration-seeded rows; rebuild the shared unit fixture.
        sale_unit = ensure_test_sale_unit()
        with catalog_scope_write():
            scope = CatalogScope.objects.create(scope_type="GLOBAL")
        with transaction.atomic(), catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=self.editor, role=CatalogRole.EDITOR, scope=scope,
            )
            CatalogRoleAssignment.objects.create(
                user=self.reviewer, role=CatalogRole.REVIEWER, scope=scope,
            )
            CatalogRoleAssignment.objects.create(
                user=self.publisher, role=CatalogRole.ADMIN, scope=scope,
            )
        self.category_revision = category_revision
        publish_revision_for_test(self.category_revision)
        self.sale_unit = sale_unit

    def _product(self, name):
        product = Product.objects.create(category=self.category_revision.category, created_by=self.editor)
        revision = create_product_revision(
            product_id=product.pk,
            category_revision_id=self.category_revision.pk,
            name=name,
            actor=self.editor,
        )
        variant = create_product_variant(
            product_id=product.pk, sale_unit_id=self.sale_unit.pk, actor=self.editor,
        )
        variant_revision = create_product_variant_revision(
            product_variant_id=variant.pk, product_revision_id=revision.pk,
            minimum_quantity="1", sale_increment="1", actor=self.editor,
        )
        requests = []
        for item_revision in (revision, variant_revision):
            request = submit_catalog_revision(
                revision=item_revision, actor=self.editor, reason="آماده‌سازی آزمون هم‌زمان",
            )
            start_catalog_review(request_id=request.pk, actor=self.reviewer)
            decide_catalog_review(
                request_id=request.pk, reviewer=self.reviewer, decision="APPROVE",
            )
            requests.append(request)
        group = create_catalog_publication_group(
            actor=self.publisher, review_request_ids=[item.pk for item in requests],
        )
        publish_catalog_publication_group(group_id=group.pk, actor=self.publisher)
        return product, revision

    def _relationship_group(self, source, target):
        revision = create_product_relationship_revision(
            relationship_type=ProductRelationshipRevision.Type.REPLACEMENT,
            source_level="PRODUCT", source_identity_id=source[0].pk,
            source_revision_id=source[1].pk,
            target_level="PRODUCT", target_identity_id=target[0].pk,
            target_revision_id=target[1].pk,
            actor=self.editor,
        )
        request = submit_catalog_revision(
            revision=revision, actor=self.editor, reason="آزمون انتشار هم‌زمان",
        )
        start_catalog_review(request_id=request.pk, actor=self.reviewer)
        decide_catalog_review(
            request_id=request.pk, reviewer=self.reviewer, decision="APPROVE",
        )
        group = create_catalog_publication_group(
            actor=self.publisher, review_request_ids=[request.pk],
        )
        return revision, group

    def test_endpoint_revision_locks_match_publication_identity_order(self):
        lower_identity = Product.objects.create(
            category=self.category_revision.category,
            created_by=self.editor,
        )
        higher_identity = Product.objects.create(
            category=self.category_revision.category,
            created_by=self.editor,
        )
        # Deliberately reverse revision creation order so identity PK and
        # revision PK order disagree.
        higher_revision = create_product_revision(
            product_id=higher_identity.pk,
            category_revision_id=self.category_revision.pk,
            name="نسخه با شناسه هویت بزرگ‌تر",
            actor=self.editor,
        )
        lower_revision = create_product_revision(
            product_id=lower_identity.pk,
            category_revision_id=self.category_revision.pk,
            name="نسخه با شناسه هویت کوچک‌تر",
            actor=self.editor,
        )

        locked_revision_ids = []
        original_select_for_update = ProductRevision.objects.select_for_update

        class RecordingQuerySet:
            def __init__(self, queryset):
                self.queryset = queryset

            def get(self, **kwargs):
                locked_revision_ids.append(kwargs["pk"])
                return self.queryset.get(**kwargs)

        def observe_revision_lock(*args, **kwargs):
            return RecordingQuerySet(original_select_for_update(*args, **kwargs))

        with patch.object(
            ProductRevision.objects,
            "select_for_update",
            side_effect=observe_revision_lock,
        ):
            create_product_relationship_revision(
                relationship_type=ProductRelationshipRevision.Type.REPLACEMENT,
                source_level="PRODUCT",
                source_identity_id=lower_identity.pk,
                source_revision_id=lower_revision.pk,
                target_level="PRODUCT",
                target_identity_id=higher_identity.pk,
                target_revision_id=higher_revision.pk,
                actor=self.editor,
            )

        self.assertGreater(higher_revision.pk, 0)
        self.assertGreater(lower_revision.pk, higher_revision.pk)
        self.assertEqual(locked_revision_ids, [lower_revision.pk, higher_revision.pk])

    def test_existing_relationship_edit_locks_identities_before_assignments(self):
        source = self._product("محصول ترتیب قفل رابطه الف")
        target = self._product("محصول ترتیب قفل رابطه ب")
        initial = create_product_relationship_revision(
            relationship_type=ProductRelationshipRevision.Type.REPLACEMENT,
            source_level="PRODUCT", source_identity_id=source[0].pk,
            source_revision_id=source[1].pk,
            target_level="PRODUCT", target_identity_id=target[0].pk,
            target_revision_id=target[1].pk,
            actor=self.editor,
        )
        events = []
        from catalog.services import relationships as relationship_service
        original_permission = relationship_service.require_catalog_permission
        original_permissions = relationship_service.require_catalog_permissions
        original_identity_lock = relationship_service.require_identity_set_effectively_active
        original_relationship_lock = ProductRelationship.objects.select_for_update

        def observe_permission(*args, **kwargs):
            events.append(("permission", kwargs.get("lock", True)))
            return original_permission(*args, **kwargs)

        def observe_permissions(actor, checks):
            checks = tuple(checks)
            events.append(("permission_batch", tuple(code for code, _ in checks)))
            return original_permissions(actor, checks)

        def observe_identity_lock(*args, **kwargs):
            events.append(("endpoint_identities", None))
            return original_identity_lock(*args, **kwargs)

        def observe_relationship_lock(*args, **kwargs):
            events.append(("relationship_identity", None))
            return original_relationship_lock(*args, **kwargs)

        with (
            patch("catalog.services.relationships.require_catalog_permission", side_effect=observe_permission),
            patch("catalog.services.relationships.require_catalog_permissions", side_effect=observe_permissions),
            patch("catalog.services.relationships.require_identity_set_effectively_active", side_effect=observe_identity_lock),
            patch.object(ProductRelationship.objects, "select_for_update", side_effect=observe_relationship_lock),
        ):
            create_product_relationship_revision(
                relationship_type=ProductRelationshipRevision.Type.REPLACEMENT,
                source_level="PRODUCT", source_identity_id=source[0].pk,
                source_revision_id=source[1].pk,
                target_level="PRODUCT", target_identity_id=target[0].pk,
                target_revision_id=target[1].pk,
                relationship_id=initial.relationship_id,
                actor=self.editor,
            )

        self.assertEqual(
            events,
            [
                ("permission", False),
                ("permission", False),
                ("endpoint_identities", None),
                ("relationship_identity", None),
                ("permission_batch", ("catalog.edit_draft", "catalog.edit_draft")),
            ],
        )

    def test_relationship_edit_and_entity_scope_creation_serialize_on_relationship_identity(self):
        source = self._product("محصول قفل هویت رابطه")
        target = self._product("محصول دامنه رابطه")
        initial = create_product_relationship_revision(
            relationship_type=ProductRelationshipRevision.Type.REPLACEMENT,
            source_level="PRODUCT",
            source_identity_id=source[0].pk,
            source_revision_id=source[1].pk,
            target_level="PRODUCT",
            target_identity_id=target[0].pk,
            target_revision_id=target[1].pk,
            actor=self.editor,
        )

        relationship_id = initial.relationship_id
        editor_id = self.editor.pk
        scope_admin_id = self.publisher.pk
        relationship_locked = Event()
        allow_edit_to_commit = Event()
        scope_create_started = Event()
        scope_worker_pid = Queue()
        outcomes = Queue()
        original_select_for_update = ProductRelationship.objects.select_for_update

        class PausingQuerySet:
            def __init__(self, queryset):
                self.queryset = queryset

            def get(self, **kwargs):
                relationship = self.queryset.get(**kwargs)
                if current_thread().name == "relationship-edit-lock-worker":
                    relationship_locked.set()
                    if not allow_edit_to_commit.wait(timeout=15):
                        raise TimeoutError("Timed out releasing the relationship edit lock.")
                return relationship

        def observe_relationship_lock(*args, **kwargs):
            return PausingQuerySet(original_select_for_update(*args, **kwargs))

        def relationship_edit_worker():
            close_old_connections()
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                actor = User.objects.get(pk=editor_id)
                revision = create_product_relationship_revision(
                    relationship_id=relationship_id,
                    relationship_type=ProductRelationshipRevision.Type.REPLACEMENT,
                    source_level="PRODUCT",
                    source_identity_id=source[0].pk,
                    source_revision_id=source[1].pk,
                    target_level="PRODUCT",
                    target_identity_id=target[0].pk,
                    target_revision_id=target[1].pk,
                    actor=actor,
                    rationale="ویرایش هم‌زمان برای آزمون ترتیب قفل",
                )
                outcomes.put(("relationship_edited", revision.pk))
            except BaseException as exc:
                outcomes.put(("edit_error", exc))
            finally:
                close_old_connections()

        def entity_scope_worker():
            close_old_connections()
            try:
                actor = User.objects.get(pk=scope_admin_id)
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    scope_worker_pid.put(cursor.fetchone()[0])
                scope_create_started.set()
                relationship = ProductRelationship.objects.get(pk=relationship_id)
                scope, created = get_or_create_catalog_scope(
                    actor=actor,
                    scope_type="ENTITY",
                    target=relationship,
                )
                outcomes.put(("scope_created" if created else "scope_existing", scope.pk))
            except BaseException as exc:
                outcomes.put(("scope_error", exc))
            finally:
                close_old_connections()

        edit_thread = Thread(
            target=relationship_edit_worker,
            name="relationship-edit-lock-worker",
            daemon=True,
        )
        scope_thread = Thread(
            target=entity_scope_worker,
            name="relationship-entity-scope-worker",
            daemon=True,
        )
        audit_count_before = CatalogAuditEvent.objects.filter(
            action="CATALOG_SCOPE_CREATED"
        ).count()
        outbox_count_before = CatalogOutboxEvent.objects.filter(
            event_type="catalog.governance.scope_created.v1"
        ).count()

        with patch.object(
            ProductRelationship.objects,
            "select_for_update",
            side_effect=observe_relationship_lock,
        ):
            edit_thread.start()
            try:
                self.assertTrue(
                    relationship_locked.wait(timeout=10),
                    "Relationship edit did not acquire the relationship identity lock.",
                )
                scope_thread.start()
                self.assertTrue(
                    scope_create_started.wait(timeout=10),
                    "ENTITY Scope creation worker did not start.",
                )
                scope_pid = scope_worker_pid.get(timeout=5)
                deadline = time.monotonic() + 8
                waiting_on_relationship = False
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            SELECT wait_event_type, query
                              FROM pg_stat_activity
                             WHERE pid = %s
                            """,
                            [scope_pid],
                        )
                        row = cursor.fetchone()
                    if (
                        row
                        and row[0] == "Lock"
                        and "catalog_productrelationship" in row[1]
                    ):
                        waiting_on_relationship = True
                        break
                    time.sleep(0.05)
                self.assertTrue(
                    waiting_on_relationship,
                    "ENTITY Scope creation did not wait on the ProductRelationship identity lock.",
                )
            finally:
                allow_edit_to_commit.set()

        edit_thread.join(timeout=20)
        if scope_thread.ident is not None:
            scope_thread.join(timeout=20)
        self.assertFalse(edit_thread.is_alive(), "Relationship edit worker did not finish.")
        self.assertFalse(scope_thread.is_alive(), "ENTITY Scope worker deadlocked.")

        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertTrue(
            any(kind == "relationship_edited" for kind, _ in results),
            results,
        )
        self.assertTrue(
            any(kind == "scope_created" for kind, _ in results),
            results,
        )
        scope = CatalogScope.objects.get(
            scope_type="ENTITY",
            product_relationship_id=relationship_id,
        )
        self.assertEqual(
            CatalogScope.objects.filter(
                scope_type="ENTITY",
                product_relationship_id=relationship_id,
            ).count(),
            1,
        )
        self.assertEqual(
            CatalogAuditEvent.objects.filter(action="CATALOG_SCOPE_CREATED").count(),
            audit_count_before + 1,
        )
        self.assertEqual(
            CatalogOutboxEvent.objects.filter(
                event_type="catalog.governance.scope_created.v1"
            ).count(),
            outbox_count_before + 1,
        )
        self.assertTrue(
            any(kind == "scope_created" and value == scope.pk for kind, value in results),
            results,
        )

    def test_relationship_edit_and_publication_do_not_invert_revision_identity_assignment(self):
        first = self._product("محصول قفل رابطه الف")
        second = self._product("محصول قفل رابطه ب")
        revision, group = self._relationship_group(first, second)
        publication_identity_locked = Event()
        allow_publication_to_continue = Event()
        outcomes = Queue()
        pid_queue = Queue()
        publisher_id = self.publisher.pk
        group_id = group.pk
        relationship_id = revision.relationship_id
        from catalog.services import publication as publication_service
        original_identity_lock = publication_service.require_identity_set_effectively_active

        def pause_publication_after_identity_lock(identities):
            result = original_identity_lock(identities)
            if current_thread().name == "relationship-publication-worker":
                publication_identity_locked.set()
                if not allow_publication_to_continue.wait(timeout=15):
                    raise TimeoutError("Timed out releasing relationship publication locks.")
            return result

        def publication_worker():
            close_old_connections()
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                actor = User.objects.get(pk=publisher_id)
                publish_catalog_publication_group(group_id=group_id, actor=actor)
                outcomes.put(("published", None))
            except BaseException as exc:
                outcomes.put(("publication_error", exc))
            finally:
                close_old_connections()

        def relationship_edit_worker():
            close_old_connections()
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    pid_queue.put(cursor.fetchone()[0])
                actor = User.objects.get(pk=publisher_id)
                create_product_relationship_revision(
                    relationship_id=relationship_id,
                    relationship_type=ProductRelationshipRevision.Type.REPLACEMENT,
                    source_level="PRODUCT",
                    source_identity_id=first[0].pk,
                    source_revision_id=first[1].pk,
                    target_level="PRODUCT",
                    target_identity_id=second[0].pk,
                    target_revision_id=second[1].pk,
                    actor=actor,
                )
                outcomes.put(("relationship_edited", None))
            except BaseException as exc:
                outcomes.put(("edit_error", exc))
            finally:
                close_old_connections()

        publication_thread = Thread(
            target=publication_worker, name="relationship-publication-worker", daemon=True,
        )
        edit_thread = Thread(
            target=relationship_edit_worker, name="relationship-edit-worker", daemon=True,
        )
        with patch(
            "catalog.services.publication.require_identity_set_effectively_active",
            side_effect=pause_publication_after_identity_lock,
        ):
            publication_thread.start()
            try:
                self.assertTrue(
                    publication_identity_locked.wait(timeout=10),
                    "Publication did not lock endpoint identities.",
                )
                edit_thread.start()
                edit_pid = pid_queue.get(timeout=10)
                waiting_on_lock = False
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                            [edit_pid],
                        )
                        row = cursor.fetchone()
                    if row and row[0] == "Lock":
                        waiting_on_lock = True
                        break
                    time.sleep(0.05)
                self.assertTrue(
                    waiting_on_lock,
                    "Relationship edit did not wait on publication's endpoint revision locks.",
                )
            finally:
                allow_publication_to_continue.set()

        publication_thread.join(timeout=25)
        edit_thread.join(timeout=25)
        self.assertFalse(publication_thread.is_alive(), "Relationship publication deadlocked.")
        self.assertFalse(edit_thread.is_alive(), "Relationship edit deadlocked.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertTrue(any(kind == "published" for kind, _ in results), results)
        self.assertTrue(any(kind == "relationship_edited" for kind, _ in results), results)

    def test_concurrent_reverse_replacements_cannot_both_publish(self):
        first = self._product("محصول هم‌زمان الف")
        second = self._product("محصول هم‌زمان ب")
        forward_revision, forward_group = self._relationship_group(first, second)
        reverse_revision, reverse_group = self._relationship_group(second, first)

        barrier = Barrier(2)
        outcomes = Queue()
        actor_id = self.publisher.pk

        def publish(group_id):
            close_old_connections()
            try:
                barrier.wait(timeout=15)
                actor = User.objects.get(pk=actor_id)
                publish_catalog_publication_group(group_id=group_id, actor=actor)
                outcomes.put(("published", group_id, None))
            except BaseException as exc:
                outcomes.put(("failed", group_id, exc))
            finally:
                close_old_connections()

        threads = [
            Thread(target=publish, args=(forward_group.pk,), daemon=True),
            Thread(target=publish, args=(reverse_group.pk,), daemon=True),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertFalse(any(thread.is_alive() for thread in threads), "انتشار هم‌زمان به بن‌بست یا توقف رسید.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        successes = [item for item in results if item[0] == "published"]
        failures = [item for item in results if item[0] == "failed"]
        self.assertEqual(len(successes), 1, results)
        self.assertEqual(len(failures), 1, results)
        self.assertIsInstance(failures[0][2], DatabaseError)

        forward_revision.refresh_from_db()
        reverse_revision.refresh_from_db()
        self.assertEqual(
            sorted((forward_revision.status, reverse_revision.status)),
            ["DRAFT", "PUBLISHED"],
        )

