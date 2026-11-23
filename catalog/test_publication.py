from catalog.test_helpers import (
    publish_revision_for_test as publish_fixture_revision,
    _fixture_governance_actors,
)
from decimal import Decimal
from unittest.mock import patch
from queue import Queue
from threading import Event, Thread, current_thread
import time

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import (
    DatabaseError, IntegrityError, close_old_connections, connections,
    connection, transaction,
)
from django.test import TestCase, TransactionTestCase

from catalog.models import (
    CatalogAuditEvent,
    CatalogOutboxEvent,
    BrandRevision,
    CatalogPublicationGroup,
    CatalogPublicationGroupMember,
    CatalogReviewRequest,
    CatalogRole,
    CatalogRoleAssignment,
    CatalogScope,
    Category,
    CategoryRevision,
    Brand,
    Product,
    ProductModel,
    ProductModelRevision,
    ProductRevision,
    ProductVariant,
    ProductVariantRevision,
    PackageType,
    VariantPackage,
    catalog_assignment_write,
    catalog_scope_write)
from measurement.models import SaleUnit
from catalog.test_helpers import ensure_test_sale_unit

from catalog.services.publication import (
    create_catalog_publication_group,
    publish_catalog_publication_group)
from catalog.services.brands import create_brand_revision
from catalog.services.lifecycle import require_identity_set_effectively_active
from catalog.services.variant_packages import create_variant_package_revision
from catalog.services.revisions import (
    create_category_revision,
    create_product_model_revision,
    create_product_revision,
    create_product_variant_revision)
from catalog.services.review import (
    decide_catalog_review,
    start_catalog_review,
    submit_catalog_revision)

User = get_user_model()


class CatalogPublicationGroupTests(TestCase):
    def setUp(self):
        # Create permission rows and GLOBAL role assignments before any
        # governed revision writes; authorization is enforced at service entry.
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        self.category = Category.objects.create()
        self.category_revision = create_category_revision(
            category_id=self.category.pk, name="دسته پایه", actor=self.editor
        )
        publish_fixture_revision(self.category_revision)
        self.scope = CatalogScope.objects.get(scope_type="GLOBAL")

    def _approved_request(self, revision):
        request = submit_catalog_revision(
            revision=revision,
            actor=self.editor,
            reason="آماده‌سازی انتشار کاتالوگ")
        start_catalog_review(request_id=request.pk, actor=self.reviewer)
        decide_catalog_review(
            request_id=request.pk,
            reviewer=self.reviewer,
            decision="APPROVE")
        request.refresh_from_db()
        self.assertEqual(request.status, CatalogReviewRequest.Status.APPROVED)
        return request

    def _product_family_requests(self, *, brand_revision_id=None):
        product = Product.objects.create(category=self.category_revision.category, created_by=self.editor)
        product_revision = create_product_revision(
            product_id=product.pk,
            category_revision_id=self.category_revision.pk,
            name="محصول نمونه",
            brand_revision_id=brand_revision_id,
            actor=self.editor)
        product_model = ProductModel.objects.create(
            product=product, created_by=self.editor
        )
        model_revision = create_product_model_revision(
            product_model_id=product_model.pk,
            product_revision_id=product_revision.pk,
            name="مدل نمونه",
            actor=self.editor)
        sale_unit = SaleUnit.objects.get(measurement_unit__code="ea")
        variant = ProductVariant.objects.create(
            product=product,
            product_model=product_model,
            sale_unit=sale_unit,
            created_by=self.editor)
        variant_revision = create_product_variant_revision(
            product_variant_id=variant.pk,
            product_revision_id=product_revision.pk,
            product_model_revision_id=model_revision.pk,
            minimum_quantity=Decimal("1"),
            sale_increment=Decimal("1"),
            actor=self.editor)
        return (
            product,
            product_model,
            variant,
            product_revision,
            model_revision,
            variant_revision,
            self._approved_request(product_revision),
            self._approved_request(model_revision),
            self._approved_request(variant_revision))

    def test_group_requires_approved_publish_requests(self):
        product = Product.objects.create(category=self.category_revision.category, created_by=self.editor)
        revision = create_product_revision(
            product_id=product.pk,
            category_revision_id=self.category_revision.pk,
            name="محصول پیش‌نویس",
            actor=self.editor)
        request = submit_catalog_revision(
            revision=revision,
            actor=self.editor,
            reason="بررسی")
        with self.assertRaises(ValidationError):
            create_catalog_publication_group(
                actor=self.publisher,
                review_request_ids=[request.pk])

    def test_publisher_permission_is_fail_closed(self):
        product = Product.objects.create(category=self.category_revision.category, created_by=self.editor)
        revision = create_product_revision(
            product_id=product.pk,
            category_revision_id=self.category_revision.pk,
            name="محصول مجوز",
            actor=self.editor)
        request = self._approved_request(revision)
        with catalog_assignment_write():
            assignment = CatalogRoleAssignment.objects.get(
                user=self.publisher, role=CatalogRole.ADMIN
            )
            assignment.revoke(actor=self.publisher)
        with self.assertRaises(PermissionDenied):
            create_catalog_publication_group(
                actor=self.publisher,
                review_request_ids=[request.pk])

    def test_request_cannot_belong_to_two_groups(self):
        product = Product.objects.create(category=self.category_revision.category, created_by=self.editor)
        revision = create_product_revision(
            product_id=product.pk,
            category_revision_id=self.category_revision.pk,
            name="محصول یکتا",
            actor=self.editor)
        request = self._approved_request(revision)
        first = create_catalog_publication_group(
            actor=self.publisher, review_request_ids=[request.pk]
        )
        self.assertEqual(first.members.count(), 1)
        with self.assertRaises(ValidationError):
            create_catalog_publication_group(
                actor=self.publisher, review_request_ids=[request.pk]
            )

    def test_membership_is_immutable_in_database(self):
        product = Product.objects.create(category=self.category_revision.category, created_by=self.editor)
        revision = create_product_revision(
            product_id=product.pk,
            category_revision_id=self.category_revision.pk,
            name="عضویت immutable",
            actor=self.editor)
        request = self._approved_request(revision)
        group = create_catalog_publication_group(
            actor=self.publisher, review_request_ids=[request.pk]
        )
        member = group.members.get()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_catalogpublicationgroupmember SET position = %s WHERE id = %s",
                        [99, member.pk])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM catalog_catalogpublicationgroupmember WHERE id = %s",
                        [member.pk])

    def test_inactive_package_type_is_rejected_by_governed_publication(self):
        (
            product, product_model, variant, product_revision, model_revision,
            variant_revision, product_request, model_request, variant_request,
        ) = self._product_family_requests()
        family_group = create_catalog_publication_group(
            actor=self.publisher,
            review_request_ids=[product_request.pk, model_request.pk, variant_request.pk],
        )
        publish_catalog_publication_group(group_id=family_group.pk, actor=self.publisher)

        package_type = PackageType.objects.create(code="case-test", name="کارتن")
        package = VariantPackage.objects.create(product_variant=variant)
        package_revision = create_variant_package_revision(
            variant_package_id=package.pk,
            product_variant_revision_id=variant_revision.pk,
            package_type_id=package_type.pk,
            name="کارتن آزمایشی",
            packaging_level="CASE",
            quantity="12",
            actor=self.editor,
        )
        request = self._approved_request(package_revision)
        package_type.is_active = False
        package_type.save(update_fields=("is_active",))

        with self.assertRaises(ValidationError):
            create_catalog_publication_group(
                actor=self.publisher,
                review_request_ids=[request.pk],
            )

    def test_legacy_direct_publication_service_entrypoints_are_not_exported(self):
        import catalog.services as services
        from catalog.services import revisions, brands, variant_packages

        removed = (
            (services, "publish_category_revision"),
            (services, "publish_attribute_definition_revision"),
            (services, "publish_attribute_choice_revision"),
            (services, "publish_brand_revision"),
            (services, "publish_variant_package_revision"),
            (revisions, "publish_category_revision"),
            (revisions, "publish_attribute_definition_revision"),
            (revisions, "publish_attribute_choice_revision"),
            (brands, "publish_brand_revision"),
            (variant_packages, "publish_variant_package_revision"),
        )
        for module, name in removed:
            with self.subTest(module=module.__name__, name=name):
                self.assertFalse(hasattr(module, name))

    def test_product_family_pins_and_atomically_publishes_exact_brand_revision(self):
        brand = Brand.objects.create(created_by=self.editor)
        brand_revision = create_brand_revision(
            brand_id=brand.pk,
            canonical_name="برند نمونه",
            actor=self.editor)
        (
            product, product_model, variant, product_revision, model_revision,
            variant_revision, product_request, model_request, variant_request) = self._product_family_requests(brand_revision_id=brand_revision.pk)
        brand_request = self._approved_request(brand_revision)

        # A draft BrandRevision must travel in the same atomic publication group.
        with self.assertRaises(ValidationError):
            create_catalog_publication_group(
                actor=self.publisher,
                review_request_ids=[
                    product_request.pk, model_request.pk, variant_request.pk,
                ])

        group = create_catalog_publication_group(
            actor=self.publisher,
            review_request_ids=[
                brand_request.pk, product_request.pk,
                model_request.pk, variant_request.pk,
            ])
        publish_catalog_publication_group(group_id=group.pk, actor=self.publisher)

        brand.refresh_from_db()
        product_revision.refresh_from_db()
        self.assertEqual(brand.current_published_revision_id, brand_revision.pk)
        self.assertEqual(product_revision.brand_revision_id, brand_revision.pk)
        self.assertEqual(product_revision.brand_revision.brand_id, brand.pk)
        # Model and Variant inherit the canonical Brand through their exact ProductRevision pin.
        self.assertEqual(model_revision.product_revision.brand_revision_id, brand_revision.pk)
        self.assertEqual(variant_revision.product_revision.brand_revision_id, brand_revision.pk)

    def test_database_rejects_publishing_product_with_draft_brand_revision(self):
        brand = Brand.objects.create(created_by=self.editor)
        brand_revision = create_brand_revision(
            brand_id=brand.pk,
            canonical_name="برند هنوز منتشرنشده",
            actor=self.editor)
        product = Product.objects.create(category=self.category_revision.category, created_by=self.editor)
        revision = create_product_revision(
            product_id=product.pk,
            category_revision_id=self.category_revision.pk,
            name="محصول با برند پیش‌نویس",
            brand_revision_id=brand_revision.pk,
            actor=self.editor)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_productrevision "
                        "SET status = 'PUBLISHED', published_at = NOW() WHERE id = %s",
                        [revision.pk])

    def test_product_model_family_publishes_atomically(self):
        (
            product, product_model, variant, product_revision, model_revision,
            variant_revision, product_request, model_request, variant_request) = self._product_family_requests()
        group = create_catalog_publication_group(
            actor=self.publisher,
            review_request_ids=[
                product_request.pk, model_request.pk, variant_request.pk,
            ])
        audit_count_before = CatalogAuditEvent.objects.filter(action="REVISION_PUBLISHED").count()
        outbox_count_before = CatalogOutboxEvent.objects.filter(
            event_type="catalog.revision.published.v1"
        ).count()
        publish_catalog_publication_group(
            group_id=group.pk, actor=self.publisher
        )

        product.refresh_from_db()
        product_model.refresh_from_db()
        variant.refresh_from_db()
        product_revision.refresh_from_db()
        model_revision.refresh_from_db()
        variant_revision.refresh_from_db()
        product_request.refresh_from_db()
        model_request.refresh_from_db()
        variant_request.refresh_from_db()
        group.refresh_from_db()

        self.assertEqual(product.current_published_revision_id, product_revision.pk)
        self.assertEqual(product_model.current_published_revision_id, model_revision.pk)
        self.assertEqual(variant.current_published_revision_id, variant_revision.pk)
        self.assertEqual(product_revision.status, "PUBLISHED")
        self.assertEqual(model_revision.status, "PUBLISHED")
        self.assertEqual(variant_revision.status, "PUBLISHED")
        self.assertEqual(product_request.status, CatalogReviewRequest.Status.PUBLISHED)
        self.assertEqual(model_request.status, CatalogReviewRequest.Status.PUBLISHED)
        self.assertEqual(variant_request.status, CatalogReviewRequest.Status.PUBLISHED)
        self.assertEqual(group.status, CatalogPublicationGroup.Status.PUBLISHED)
        self.assertEqual(
            CatalogAuditEvent.objects.filter(action="REVISION_PUBLISHED").count() - audit_count_before, 3
        )
        self.assertEqual(
            CatalogOutboxEvent.objects.filter(event_type="catalog.revision.published.v1").count() - outbox_count_before, 3
        )
        self.assertTrue(
            CatalogOutboxEvent.objects.filter(
                event_type="catalog.publication_group.published.v1",
                aggregate_id=group.pk).exists()
        )

    def test_publication_rolls_back_all_targets_on_failure(self):
        category_a = Category.objects.create()
        category_b = Category.objects.create()
        revision_a = create_category_revision(
            category_id=category_a.pk, name="الف", actor=self.editor
        )
        revision_b = create_category_revision(
            category_id=category_b.pk, name="ب", actor=self.editor
        )
        request_a = self._approved_request(revision_a)
        request_b = self._approved_request(revision_b)
        group = create_catalog_publication_group(
            actor=self.publisher,
            review_request_ids=[request_a.pk, request_b.pk])

        original = __import__("catalog.services.publication", fromlist=["record_catalog_event"]).record_catalog_event
        calls = {"count": 0}

        def fail_after_first(*args, **kwargs):
            if kwargs.get("action") == "REVISION_PUBLISHED":
                calls["count"] += 1
                if calls["count"] == 2:
                    raise RuntimeError("forced publication failure")
            return original(*args, **kwargs)

        with patch("catalog.services.publication.record_catalog_event", side_effect=fail_after_first):
            with self.assertRaises(RuntimeError):
                publish_catalog_publication_group(
                    group_id=group.pk, actor=self.publisher
                )

        revision_a.refresh_from_db()
        revision_b.refresh_from_db()
        request_a.refresh_from_db()
        request_b.refresh_from_db()
        group.refresh_from_db()
        self.assertEqual(revision_a.status, "DRAFT")
        self.assertEqual(revision_b.status, "DRAFT")
        self.assertEqual(request_a.status, CatalogReviewRequest.Status.APPROVED)
        self.assertEqual(request_b.status, CatalogReviewRequest.Status.APPROVED)
        self.assertEqual(group.status, CatalogPublicationGroup.Status.DRAFT)
        self.assertIsNone(category_a.current_published_revision_id)
        self.assertIsNone(category_b.current_published_revision_id)

    def test_repeat_publication_is_rejected(self):
        category = Category.objects.create()
        revision = create_category_revision(
            category_id=category.pk,
            name="انتشار تکراری",
            actor=self.editor)
        request = self._approved_request(revision)
        group = create_catalog_publication_group(
            actor=self.publisher, review_request_ids=[request.pk]
        )
        publish_catalog_publication_group(group_id=group.pk, actor=self.publisher)
        with self.assertRaises(ValidationError):
            publish_catalog_publication_group(
                group_id=group.pk, actor=self.publisher
            )

    def test_group_requires_complete_product_family(self):
        (
            product, product_model, variant, product_revision, model_revision,
            variant_revision, product_request, model_request, variant_request) = self._product_family_requests()
        with self.assertRaises(ValidationError):
            create_catalog_publication_group(
                actor=self.publisher,
                review_request_ids=[product_request.pk, variant_request.pk])

    def test_database_revision_publication_requires_exact_group_context(self):
        product = Product.objects.create(category=self.category_revision.category, created_by=self.editor)
        revision = create_product_revision(
            product_id=product.pk,
            category_revision_id=self.category_revision.pk,
            name="انتشار مستقیم ممنوع",
            actor=self.editor,
        )
        request = self._approved_request(revision)
        group = create_catalog_publication_group(
            actor=self.publisher, review_request_ids=[request.pk]
        )

        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_productrevision "
                        "SET status = 'PUBLISHED', published_at = NOW(), published_by_id = %s "
                        "WHERE id = %s",
                        [self.publisher.pk, revision.pk],
                    )

        revision.refresh_from_db()
        group.refresh_from_db()
        self.assertEqual(revision.status, "DRAFT")
        self.assertEqual(group.status, CatalogPublicationGroup.Status.DRAFT)

    def test_database_revision_content_is_frozen_after_review_submission(self):
        product = Product.objects.create(category=self.category_revision.category, created_by=self.editor)
        revision = create_product_revision(
            product_id=product.pk,
            category_revision_id=self.category_revision.pk,
            name="محتوای بررسی‌شده",
            actor=self.editor,
        )
        submit_catalog_revision(
            revision=revision,
            actor=self.editor,
            reason="ارسال برای بررسی",
        )

        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_productrevision SET name = %s WHERE id = %s",
                        ["محتوای دستکاری‌شده", revision.pk],
                    )

    def test_database_identity_pointer_rejects_draft_or_foreign_revision(self):
        (
            product_a,
            product_model,
            variant,
            revision_a,
            model_revision,
            variant_revision,
            product_request,
            model_request,
            variant_request,
        ) = self._product_family_requests()
        product_b = Product.objects.create(category=self.category_revision.category, created_by=self.editor)

        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_product SET current_published_revision_id = %s WHERE id = %s",
                        [revision_a.pk, product_a.pk],
                    )

        # ProductRevision publication is governed as a complete Product/Model/Variant
        # family, so publish the exact approved family group before testing a foreign pin.
        group = create_catalog_publication_group(
            actor=self.publisher,
            review_request_ids=[
                product_request.pk,
                model_request.pk,
                variant_request.pk,
            ],
        )
        publish_catalog_publication_group(group_id=group.pk, actor=self.publisher)

        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_product SET current_published_revision_id = %s WHERE id = %s",
                        [revision_a.pk, product_b.pk],
                    )

    def test_database_publication_context_triggers_cover_all_non_relationship_families(self):
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE tgname LIKE '%_publication_context_guard'),
                    COUNT(*) FILTER (WHERE tgname LIKE '%_current_revision_context_guard')
                FROM pg_trigger
                WHERE NOT tgisinternal
                  AND tgname NOT LIKE 'RI_ConstraintTrigger%'
                """
            )
            revision_trigger_count, identity_trigger_count = cursor.fetchone()

        self.assertEqual(revision_trigger_count, 8)
        self.assertEqual(identity_trigger_count, 8)



class ProductRevisionPublicationLockOrderTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        if connection.vendor != "postgresql":
            self.skipTest("This lock-order regression requires PostgreSQL.")
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        self.category = Category.objects.create()
        category_revision = create_category_revision(
            category_id=self.category.pk, name="دسته قفل انتشار", actor=self.editor
        )
        publish_fixture_revision(category_revision)
        # The governed fixture publication reuses the canonical GLOBAL scope.
        self.scope = CatalogScope.objects.get(scope_type="GLOBAL")

        self.brand = Brand.objects.create(created_by=self.editor)
        self.brand_revision = create_brand_revision(
            brand_id=self.brand.pk, canonical_name="برند قفل انتشار", actor=self.editor
        )
        self.product = Product.objects.create(category=self.category, created_by=self.editor)
        self.product_revision = create_product_revision(
            product_id=self.product.pk,
            category_revision_id=category_revision.pk,
            brand_revision_id=self.brand_revision.pk,
            name="محصول قفل انتشار",
            actor=self.editor,
        )
        sale_unit = ensure_test_sale_unit()

        # A ProductRevision cannot be published without at least one published
        # ProductVariantRevision. Include a minimal standalone variant in the
        # same atomic publication group so this lock-order fixture is valid.
        variant = ProductVariant.objects.create(
            product=self.product,
            sale_unit=sale_unit,
            created_by=self.editor,
        )
        variant_revision = create_product_variant_revision(
            product_variant_id=variant.pk,
            product_revision_id=self.product_revision.pk,
            minimum_quantity=Decimal("1"),
            sale_increment=Decimal("1"),
            actor=self.editor,
        )
        self.review_request_ids = []
        for revision in (
            self.brand_revision, self.product_revision, variant_revision
        ):
            request = submit_catalog_revision(
                revision=revision, actor=self.editor, reason="آزمون ترتیب قفل انتشار"
            )
            start_catalog_review(request_id=request.pk, actor=self.reviewer)
            decide_catalog_review(
                request_id=request.pk, reviewer=self.reviewer, decision="APPROVE"
            )
            self.review_request_ids.append(request.pk)
        # Deliberately reverse presentation order; row-lock acquisition
        # must still follow the closed model-priority/PK order.
        group = create_catalog_publication_group(
            actor=self.publisher,
            review_request_ids=list(reversed(self.review_request_ids)),
        )
        self.group_id = group.pk

    def test_publication_revision_row_locks_ignore_member_position_order(self):
        events = []

        class RecordingQuerySet:
            def __init__(self, queryset, label):
                self.queryset = queryset
                self.label = label

            def get(self, *args, **kwargs):
                events.append(self.label)
                return self.queryset.get(*args, **kwargs)

        def observer(manager, label):
            original = manager.select_for_update

            def select_for_update(*args, **kwargs):
                return RecordingQuerySet(original(*args, **kwargs), label)

            return select_for_update

        with (
            patch.object(
                BrandRevision.objects,
                "select_for_update",
                side_effect=observer(BrandRevision.objects, "BrandRevision"),
            ),
            patch.object(
                ProductRevision.objects,
                "select_for_update",
                side_effect=observer(ProductRevision.objects, "ProductRevision"),
            ),
            patch.object(
                ProductVariantRevision.objects,
                "select_for_update",
                side_effect=observer(ProductVariantRevision.objects, "ProductVariantRevision"),
            ),
        ):
            publish_catalog_publication_group(
                group_id=self.group_id, actor=self.publisher,
            )

        self.assertEqual(
            events,
            ["BrandRevision", "ProductRevision", "ProductVariantRevision"],
        )

    def test_brand_owner_identity_is_locked_before_publish_permission(self):
        events = []
        original_brand_lock = Brand.objects.select_for_update
        from catalog.services import publication as publication_service
        original_permissions = publication_service.require_catalog_permissions

        def observe_brand_lock(*args, **kwargs):
            events.append("brand_identity")
            return original_brand_lock(*args, **kwargs)

        def observe_permissions(actor, checks):
            events.append("permission")
            return original_permissions(actor, checks)

        with (
            patch.object(Brand.objects, "select_for_update", side_effect=observe_brand_lock),
            patch("catalog.services.publication.require_catalog_permissions", side_effect=observe_permissions),
        ):
            publish_catalog_publication_group(group_id=self.group_id, actor=self.publisher)

        self.assertIn("brand_identity", events)
        self.assertIn("permission", events)
        self.assertLess(events.index("brand_identity"), events.index("permission"))

    def test_concurrent_brand_alias_and_publication_do_not_invert_owner_assignment_locks(self):
        alias_locked = Event()
        publication_at_brand_lock = Event()
        allow_alias_to_continue = Event()
        outcomes = Queue()
        publication_pid_queue = Queue()
        original_select_for_update = Brand.objects.select_for_update
        brand_id = self.brand.pk
        group_id = self.group_id
        publisher_id = self.publisher.pk

        class ControlledQuerySet:
            def __init__(self, queryset, mode):
                self.queryset = queryset
                self.mode = mode

            def get(self, *args, **kwargs):
                if self.mode == "alias":
                    result = self.queryset.get(*args, **kwargs)
                    alias_locked.set()
                    if not allow_alias_to_continue.wait(timeout=15):
                        raise TimeoutError("Timed out releasing the Brand alias writer.")
                    return result
                if self.mode == "publication":
                    publication_at_brand_lock.set()
                return self.queryset.get(*args, **kwargs)

        def observe_select_for_update(*args, **kwargs):
            queryset = original_select_for_update(*args, **kwargs)
            name = current_thread().name
            if name == "brand-alias-writer":
                return ControlledQuerySet(queryset, "alias")
            if name == "brand-publication-worker":
                return ControlledQuerySet(queryset, "publication")
            return queryset

        def alias_worker():
            close_old_connections()
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                actor = get_user_model().objects.get(pk=publisher_id)
                from catalog.services.brands import create_brand_alias
                create_brand_alias(
                    brand_id=brand_id,
                    alias="concurrent publication lock order",
                    actor=actor,
                )
                outcomes.put(("alias", None))
            except BaseException as exc:
                outcomes.put(("alias_error", exc))
            finally:
                close_old_connections()

        def publication_worker():
            close_old_connections()
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    publication_pid_queue.put(cursor.fetchone()[0])
                actor = get_user_model().objects.get(pk=publisher_id)
                publish_catalog_publication_group(group_id=group_id, actor=actor)
                outcomes.put(("published", None))
            except BaseException as exc:
                outcomes.put(("publication_error", exc))
            finally:
                close_old_connections()

        alias_thread = Thread(target=alias_worker, name="brand-alias-writer", daemon=True)
        publication_thread = Thread(
            target=publication_worker, name="brand-publication-worker", daemon=True,
        )

        with patch.object(
            Brand.objects,
            "select_for_update",
            side_effect=observe_select_for_update,
        ):
            alias_thread.start()
            try:
                self.assertTrue(alias_locked.wait(timeout=10), "Alias writer did not lock Brand.")
                publication_thread.start()
                self.assertTrue(
                    publication_at_brand_lock.wait(timeout=10),
                    "Publication did not reach the Brand owner lock before permissions.",
                )
                publication_pid = publication_pid_queue.get(timeout=10)
                publication_waiting = False
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                            [publication_pid],
                        )
                        row = cursor.fetchone()
                    if row and row[0] == "Lock":
                        publication_waiting = True
                        break
                    time.sleep(0.05)
                self.assertTrue(publication_waiting, "Publication did not wait on the Brand row.")
            finally:
                allow_alias_to_continue.set()

        alias_thread.join(timeout=25)
        publication_thread.join(timeout=25)
        self.assertFalse(alias_thread.is_alive(), "Brand alias writer deadlocked.")
        self.assertFalse(publication_thread.is_alive(), "Publication worker deadlocked.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertTrue(any(kind == "alias" for kind, _ in results), results)
        self.assertTrue(any(kind == "published" for kind, _ in results), results)

    def test_concurrent_variant_package_creation_and_publication_do_not_invert_identity_assignment(self):
        publication_identity_locked = Event()
        allow_publication_to_continue = Event()
        outcomes = Queue()
        pid_queue = Queue()
        group_id = self.group_id
        publisher_id = self.publisher.pk
        from catalog.services import publication as publication_service
        from catalog.services.variant_packages import create_variant_package
        from catalog.models import ProductVariant
        variant_id = ProductVariant.objects.get(product_id=self.product.pk).pk
        original_identity_lock = publication_service.require_identity_set_effectively_active

        def pause_publication_after_identity_lock(identities):
            result = original_identity_lock(identities)
            if current_thread().name == "variant-publication-worker":
                publication_identity_locked.set()
                if not allow_publication_to_continue.wait(timeout=15):
                    raise TimeoutError("Timed out releasing publication identity locks.")
            return result

        def publication_worker():
            close_old_connections()
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                actor = get_user_model().objects.get(pk=publisher_id)
                publish_catalog_publication_group(group_id=group_id, actor=actor)
                outcomes.put(("published", None))
            except BaseException as exc:
                outcomes.put(("publication_error", exc))
            finally:
                close_old_connections()

        def package_worker():
            close_old_connections()
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    pid_queue.put(cursor.fetchone()[0])
                actor = get_user_model().objects.get(pk=publisher_id)
                create_variant_package(product_variant_id=variant_id, actor=actor)
                outcomes.put(("package_created", None))
            except BaseException as exc:
                outcomes.put(("package_error", exc))
            finally:
                close_old_connections()

        publication_thread = Thread(
            target=publication_worker, name="variant-publication-worker", daemon=True,
        )
        package_thread = Thread(
            target=package_worker, name="variant-package-creator", daemon=True,
        )
        with patch(
            "catalog.services.publication.require_identity_set_effectively_active",
            side_effect=pause_publication_after_identity_lock,
        ):
            publication_thread.start()
            try:
                self.assertTrue(
                    publication_identity_locked.wait(timeout=10),
                    "Publication did not lock the Product-family identity chain.",
                )
                package_thread.start()
                package_pid = pid_queue.get(timeout=10)
                waiting_on_lock = False
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                            [package_pid],
                        )
                        row = cursor.fetchone()
                    if row and row[0] == "Lock":
                        waiting_on_lock = True
                        break
                    time.sleep(0.05)
                self.assertTrue(
                    waiting_on_lock,
                    "Package creation did not wait on publication's identity lock.",
                )
            finally:
                allow_publication_to_continue.set()

        publication_thread.join(timeout=25)
        package_thread.join(timeout=25)
        self.assertFalse(publication_thread.is_alive(), "Publication worker deadlocked.")
        self.assertFalse(package_thread.is_alive(), "Package creator deadlocked.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertTrue(any(kind == "published" for kind, _ in results), results)
        self.assertTrue(any(kind == "package_created" for kind, _ in results), results)

    def test_product_revision_creation_and_brand_publication_use_consistent_lock_order(self):
        creator_at_brand_lock = Event()
        allow_creator = Event()
        publisher_at_identity_lock = Event()
        outcomes = Queue()
        product_id = self.product.pk
        brand_revision_id = self.brand_revision.pk
        category_revision_id = self.product_revision.category_revision_id
        group_id = self.group_id
        editor_id = self.editor.pk
        publisher_id = self.publisher.pk
        real_brand_lock = BrandRevision.objects.select_for_update
        real_identity_lock = require_identity_set_effectively_active

        def pause_creator_brand_lock(*args, **kwargs):
            if current_thread().name == "catalog-product-revision-creator":
                creator_at_brand_lock.set()
                if not allow_creator.wait(timeout=20):
                    raise TimeoutError("Timed out waiting to continue ProductRevision creation.")
            return real_brand_lock(*args, **kwargs)

        def observe_publication_identity_lock(identities):
            if current_thread().name == "catalog-publication-worker":
                publisher_at_identity_lock.set()
            return real_identity_lock(identities)

        def create_revision_worker():
            close_old_connections()
            try:
                actor = User.objects.get(pk=editor_id)
                revision = create_product_revision(
                    product_id=product_id,
                    category_revision_id=category_revision_id,
                    brand_revision_id=brand_revision_id,
                    name="نسخه هم‌زمان محصول",
                    actor=actor,
                )
                outcomes.put(("created", revision.pk))
            except BaseException as exc:
                outcomes.put(("creation_error", exc))
            finally:
                close_old_connections()

        def publish_worker():
            close_old_connections()
            try:
                actor = User.objects.get(pk=publisher_id)
                publish_catalog_publication_group(group_id=group_id, actor=actor)
                outcomes.put(("published", None))
            except BaseException as exc:
                outcomes.put(("publication_error", exc))
            finally:
                close_old_connections()

        creator_thread = Thread(
            target=create_revision_worker,
            name="catalog-product-revision-creator",
            daemon=True,
        )
        publisher_thread = Thread(
            target=publish_worker,
            name="catalog-publication-worker",
            daemon=True,
        )

        with patch.object(
            BrandRevision.objects, "select_for_update",
            side_effect=pause_creator_brand_lock,
        ), patch(
            "catalog.services.publication.require_identity_set_effectively_active",
            side_effect=observe_publication_identity_lock,
        ):
            creator_thread.start()
            try:
                self.assertTrue(
                    creator_at_brand_lock.wait(timeout=10),
                    "ProductRevision creator did not reach the BrandRevision lock.",
                )
                publisher_thread.start()
                self.assertTrue(
                    publisher_at_identity_lock.wait(timeout=10),
                    "Publication did not reach the Product identity lock after locking group revisions.",
                )
            finally:
                # In the old order the creator already holds Product and then
                # waits for BrandRevision, while publication holds BrandRevision
                # and waits for Product. In the corrected order the creator has
                # not acquired Product yet, so publication can finish first.
                allow_creator.set()

        creator_thread.join(timeout=25)
        publisher_thread.join(timeout=25)
        self.assertFalse(creator_thread.is_alive(), "ProductRevision creator did not finish.")
        self.assertFalse(publisher_thread.is_alive(), "Publication worker did not finish.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertTrue(any(kind == "created" for kind, _ in results), results)
        self.assertTrue(any(kind == "published" for kind, _ in results), results)
        self.product.refresh_from_db()
        self.assertEqual(
            self.product.current_published_revision_id, self.product_revision.pk
        )


class CategoryHierarchySerializationTests(TestCase):
    def setUp(self):
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        self.category = Category.objects.create()
        self.category_revision = create_category_revision(
            category_id=self.category.pk, name="دسته پایه", actor=self.editor
        )
        publish_fixture_revision(self.category_revision)

    def _approved_request(self, revision):
        request = submit_catalog_revision(
            revision=revision, actor=self.editor, reason="آماده‌سازی انتشار کاتالوگ"
        )
        start_catalog_review(request_id=request.pk, actor=self.reviewer)
        decide_catalog_review(
            request_id=request.pk, reviewer=self.reviewer, decision="APPROVE"
        )
        request.refresh_from_db()
        self.assertEqual(request.status, CatalogReviewRequest.Status.APPROVED)
        return request
    def test_database_rejects_direct_sql_category_cycle(self):
        from django.db import DatabaseError

        first = Category.objects.create(created_by=self.editor)
        second = Category.objects.create(created_by=self.editor)
        first_revision = create_category_revision(
            category_id=first.pk, name="گره اول", actor=self.editor
        )
        second_revision = create_category_revision(
            category_id=second.pk, name="گره دوم", actor=self.editor
        )

        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_categoryrevision SET parent_revision_id = %s WHERE id = %s",
                        [second_revision.pk, first_revision.pk],
                    )
                    cursor.execute(
                        "UPDATE catalog_categoryrevision SET parent_revision_id = %s WHERE id = %s",
                        [first_revision.pk, second_revision.pk],
                    )

        first_revision.refresh_from_db()
        second_revision.refresh_from_db()
        self.assertIsNone(first_revision.parent_revision_id)
        self.assertIsNone(second_revision.parent_revision_id)

    def test_category_publication_locks_child_and_parent_identities_before_pointer_update(self):
        child = Category.objects.create(created_by=self.editor)
        child_revision = create_category_revision(
            category_id=child.pk,
            name="زیرشاخه",
            parent_revision_id=self.category_revision.pk,
            actor=self.editor,
        )
        request = self._approved_request(child_revision)
        group = create_catalog_publication_group(
            actor=self.publisher, review_request_ids=[request.pk]
        )

        statements = []

        def capture_sql(execute, sql, params, many, context):
            statements.append(sql.strip().lower())
            return execute(sql, params, many, context)

        with connection.execute_wrapper(capture_sql):
            publish_catalog_publication_group(group_id=group.pk, actor=self.publisher)

        category_lock_positions = [
            index for index, sql in enumerate(statements)
            if 'from "catalog_category"' in sql and "for update" in sql
        ]
        pointer_update_positions = [
            index for index, sql in enumerate(statements)
            if 'update "catalog_category"' in sql
            and "current_published_revision_id" in sql
        ]
        self.assertTrue(category_lock_positions)
        self.assertTrue(pointer_update_positions)
        self.assertLess(max(category_lock_positions), min(pointer_update_positions))


class CategoryParentEdgeLockConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        self.parent = Category.objects.create(created_by=self.editor)
        self.parent_revision = create_category_revision(
            category_id=self.parent.pk, name="والد قفل", actor=self.editor
        )
        publish_fixture_revision(self.parent_revision)
        self.child = Category.objects.create(created_by=self.editor)

    def test_child_revision_waits_for_parent_category_identity_lock(self):
        parent_locked = Event()
        release_parent = Event()
        writer_started = Event()
        writer_done = Event()
        errors = Queue()

        def hold_parent_identity():
            close_old_connections()
            try:
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT id FROM catalog_category WHERE id = %s FOR UPDATE",
                            [self.parent.pk],
                        )
                        cursor.fetchone()
                    parent_locked.set()
                    if not release_parent.wait(timeout=10):
                        raise TimeoutError("test did not release parent Category lock")
            except Exception as exc:
                errors.put(exc)
            finally:
                close_old_connections()

        def create_child_revision():
            close_old_connections()
            try:
                writer_started.set()
                create_category_revision(
                    category_id=self.child.pk,
                    parent_revision_id=self.parent_revision.pk,
                    name="زیرشاخه هم‌زمان",
                    actor=self.editor,
                )
                writer_done.set()
            except Exception as exc:
                errors.put(exc)
            finally:
                close_old_connections()

        locker = Thread(target=hold_parent_identity)
        writer = Thread(target=create_child_revision)
        locker.start()
        self.assertTrue(parent_locked.wait(timeout=5))
        writer.start()
        self.assertTrue(writer_started.wait(timeout=5))
        self.assertFalse(
            writer_done.wait(timeout=0.25),
            "Child parent-edge creation must wait for the referenced parent identity lock.",
        )
        release_parent.set()
        self.assertTrue(writer_done.wait(timeout=5))
        locker.join(timeout=5)
        writer.join(timeout=5)
        self.assertFalse(locker.is_alive())
        self.assertFalse(writer.is_alive())
        if not errors.empty():
            raise errors.get()
        self.assertTrue(
            CategoryRevision.objects.filter(
                category=self.child, parent_revision=self.parent_revision
            ).exists()
        )


class CategoryRevisionOwnerImmutabilityTests(TestCase):
    def setUp(self):
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        self.category = Category.objects.create(created_by=self.editor)
        self.other_category = Category.objects.create(created_by=self.editor)
        self.revision = create_category_revision(
            category_id=self.category.pk, name="مالک ثابت", actor=self.editor
        )

    def test_model_save_rejects_category_owner_change(self):
        self.revision.category_id = self.other_category.pk
        with self.assertRaises(ValidationError):
            self.revision.save()
        self.revision.refresh_from_db()
        self.assertEqual(self.revision.category_id, self.category.pk)

    def test_queryset_update_cannot_bypass_category_owner_immutability(self):
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                CategoryRevision.objects.filter(pk=self.revision.pk).update(
                    category_id=self.other_category.pk
                )
        self.revision.refresh_from_db()
        self.assertEqual(self.revision.category_id, self.category.pk)

    def test_raw_sql_cannot_bypass_category_owner_immutability(self):
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_categoryrevision SET category_id = %s WHERE id = %s",
                        [self.other_category.pk, self.revision.pk],
                    )
        self.revision.refresh_from_db()
        self.assertEqual(self.revision.category_id, self.category.pk)
