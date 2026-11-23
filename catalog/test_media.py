from unittest.mock import patch
from django.core.exceptions import ValidationError
from django.contrib.auth import get_user_model
from django.db import DatabaseError, close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase
from queue import Queue
from threading import Event, Thread, current_thread

from catalog.models import CatalogMediaUsage, Product, ProductRevision, CatalogAuditEvent
from catalog.services import (
    add_catalog_media_usage, remove_catalog_media_usage, review_catalog_media_asset_rights,
    ingest_catalog_image_asset, create_category, create_category_revision,
    create_product_revision, create_product_variant, create_product_variant_revision,
    submit_catalog_revision, start_catalog_review, decide_catalog_review,
    create_catalog_publication_group, publish_catalog_publication_group,
)
from catalog.test_helpers import (
    _fixture_governance_actors, publish_revision_for_test as publish_fixture_revision,
    ensure_test_sale_unit,
)
from media_assets.models import MediaAsset

import io
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
import tempfile
import time


def image_upload():
    stream = io.BytesIO()
    Image.new("RGB", (32, 24), (20, 100, 160)).save(stream, format="PNG")
    return SimpleUploadedFile("catalog.png", stream.getvalue(), content_type="image/png")


class CatalogMediaUsageTests(TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.settings_override = override_settings(PRIVATE_MEDIA_ROOT=self.tempdir.name)
        self.settings_override.enable()
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        category = create_category(actor=self.editor)
        category_revision = create_category_revision(actor=self.editor, category_id=category.pk, name="Media category")
        product = Product.objects.create(category=category, created_by=self.editor)
        self.product_revision = create_product_revision(actor=self.editor, 
            product_id=product.pk, category_revision_id=category_revision.pk, name="Media product"
        )
        self.asset = ingest_catalog_image_asset(uploaded_file=image_upload(), actor=self.editor)
        self.asset = review_catalog_media_asset_rights(
            asset_id=self.asset.pk, actor=self.reviewer, approved=True,
            rights_basis="user-owned", permitted_usage_scope="CATALOG",
            rights_evidence_reference="fixture-declaration",
        )
        self.derivative = self.asset.derivatives.get()

    def tearDown(self):
        self.settings_override.disable()
        self.tempdir.cleanup()

    def test_catalog_media_attaches_to_exact_draft_revision(self):
        usage = add_catalog_media_usage(
            owner_revision=self.product_revision,
            media_asset_id=self.asset.pk,
            media_derivative_id=self.derivative.pk,
            usage_role=CatalogMediaUsage.Role.PRIMARY_IMAGE,
            actor=self.editor,
            is_primary=True,
            alt_text="Product image",
        )
        self.assertEqual(usage.product_revision_id, self.product_revision.pk)
        self.assertEqual(usage.media_asset_id, self.asset.pk)
        self.assertTrue(CatalogAuditEvent.objects.filter(action="CATALOG_MEDIA_USAGE_ADDED", revision_id=self.product_revision.pk).exists())
        remove_catalog_media_usage(usage_id=usage.pk, actor=self.editor)
        self.assertFalse(CatalogMediaUsage.objects.filter(pk=usage.pk).exists())
        self.assertTrue(CatalogAuditEvent.objects.filter(action="CATALOG_MEDIA_USAGE_REMOVED", revision_id=self.product_revision.pk).exists())

    def test_media_usage_removal_locks_owner_and_permission_before_usage(self):
        usage = add_catalog_media_usage(
            owner_revision=self.product_revision,
            media_asset_id=self.asset.pk,
            media_derivative_id=self.derivative.pk,
            usage_role=CatalogMediaUsage.Role.GALLERY_IMAGE,
            actor=self.editor,
        )
        events = []
        from catalog.services import media as media_service
        original_permission = media_service.has_catalog_permission
        original_owner_lock = ProductRevision.objects.select_for_update
        original_usage_lock = CatalogMediaUsage.objects.select_for_update

        def observe_permission(*args, **kwargs):
            events.append("permission")
            return original_permission(*args, **kwargs)

        def observe_owner_lock(*args, **kwargs):
            events.append("owner_revision")
            return original_owner_lock(*args, **kwargs)

        def observe_usage_lock(*args, **kwargs):
            events.append("usage_row")
            return original_usage_lock(*args, **kwargs)

        with (
            patch("catalog.services.media.has_catalog_permission", side_effect=observe_permission),
            patch.object(ProductRevision.objects, "select_for_update", side_effect=observe_owner_lock),
            patch.object(CatalogMediaUsage.objects, "select_for_update", side_effect=observe_usage_lock),
        ):
            remove_catalog_media_usage(usage_id=usage.pk, actor=self.editor)

        self.assertEqual(events, ["owner_revision", "permission", "usage_row"])

    def test_store_only_asset_cannot_be_attached_to_catalog(self):
        store_asset = ingest_catalog_image_asset(uploaded_file=image_upload(), actor=self.editor)
        store_asset = review_catalog_media_asset_rights(
            asset_id=store_asset.pk, actor=self.reviewer, approved=True,
            rights_basis="store permission", permitted_usage_scope="STORE",
            rights_evidence_reference="store-only",
        )
        with self.assertRaises(ValidationError):
            add_catalog_media_usage(
                owner_revision=self.product_revision,
                media_asset_id=store_asset.pk,
                media_derivative_id=store_asset.derivatives.get().pk,
                usage_role=CatalogMediaUsage.Role.GALLERY_IMAGE,
                actor=self.publisher,
            )


    def test_unprivileged_user_cannot_upload_or_review_catalog_media(self):
        from django.contrib.auth import get_user_model
        from django.core.exceptions import PermissionDenied
        outsider = get_user_model().objects.create_user("+989199999999", password="test-only")
        with self.assertRaises(PermissionDenied):
            ingest_catalog_image_asset(uploaded_file=image_upload(), actor=outsider)
        with self.assertRaises(PermissionDenied):
            review_catalog_media_asset_rights(
                asset_id=self.asset.pk, actor=outsider, approved=False,
                rights_basis="", permitted_usage_scope="CATALOG",
            )


    def test_media_usage_freezes_when_owner_revision_is_submitted_for_review(self):
        usage = add_catalog_media_usage(
            owner_revision=self.product_revision,
            media_asset_id=self.asset.pk,
            media_derivative_id=self.derivative.pk,
            usage_role=CatalogMediaUsage.Role.GALLERY_IMAGE,
            actor=self.editor,
        )
        submit_catalog_revision(
            revision=self.product_revision,
            actor=self.editor,
            reason="Freeze media usage for review test.",
        )
        with self.assertRaises(ValidationError):
            remove_catalog_media_usage(usage_id=usage.pk, actor=self.editor)
        with self.assertRaises(DatabaseError), transaction.atomic():
            CatalogMediaUsage.objects.filter(pk=usage.pk).delete()

    def test_database_rejects_usage_with_multiple_owner_references(self):
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO catalog_catalogmediausage "
                    "(usage_role, position, is_primary, alt_text, caption, created_at, "
                    "media_asset_id, media_derivative_id, product_revision_id, "
                    "product_model_revision_id, product_variant_revision_id, variant_package_revision_id, created_by_id) "
                    "VALUES ('GALLERY_IMAGE', 1, false, '', '', NOW(), %s, %s, %s, %s, NULL, NULL, %s)",
                    [self.asset.pk, self.derivative.pk, self.product_revision.pk,
                     self.product_revision.pk, self.publisher.pk],
                )

    def test_database_rejects_media_asset_reference_rewrite(self):
        usage = add_catalog_media_usage(
            owner_revision=self.product_revision,
            media_asset_id=self.asset.pk,
            media_derivative_id=self.derivative.pk,
            usage_role=CatalogMediaUsage.Role.GALLERY_IMAGE,
            actor=self.publisher,
        )
        with self.assertRaises(DatabaseError), transaction.atomic():
            CatalogMediaUsage.objects.filter(pk=usage.pk).update(created_by_id=self.reviewer.pk)


class CatalogMediaUsageLockOrderConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.settings_override = override_settings(PRIVATE_MEDIA_ROOT=self.tempdir.name)
        self.settings_override.enable()
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        category = create_category(actor=self.editor)
        category_revision = create_category_revision(
            actor=self.editor, category_id=category.pk, name="Media lock-order category"
        )
        publish_fixture_revision(category_revision)
        product = Product.objects.create(category=category, created_by=self.editor)
        self.product_revision = create_product_revision(
            actor=self.editor,
            product_id=product.pk,
            category_revision_id=category_revision.pk,
            name="Media lock-order product",
        )
        sale_unit = ensure_test_sale_unit()
        variant = create_product_variant(
            product_id=product.pk, sale_unit_id=sale_unit.pk, actor=self.editor,
        )
        variant_revision = create_product_variant_revision(
            product_variant_id=variant.pk,
            product_revision_id=self.product_revision.pk,
            minimum_quantity="1",
            sale_increment="1",
            actor=self.editor,
        )
        asset = ingest_catalog_image_asset(uploaded_file=image_upload(), actor=self.editor)
        self.asset = review_catalog_media_asset_rights(
            asset_id=asset.pk,
            actor=self.reviewer,
            approved=True,
            rights_basis="user-owned",
            permitted_usage_scope="CATALOG",
            rights_evidence_reference="fixture-declaration",
        )
        self.derivative = self.asset.derivatives.get()
        self.usage = add_catalog_media_usage(
            owner_revision=self.product_revision,
            media_asset_id=self.asset.pk,
            media_derivative_id=self.derivative.pk,
            usage_role=CatalogMediaUsage.Role.GALLERY_IMAGE,
            actor=self.editor,
        )

        request_ids = []
        for revision in (self.product_revision, variant_revision):
            request = submit_catalog_revision(
                revision=revision, actor=self.editor, reason="media lock-order concurrency",
            )
            start_catalog_review(request_id=request.pk, actor=self.reviewer)
            decide_catalog_review(
                request_id=request.pk, reviewer=self.reviewer, decision="APPROVE",
            )
            request_ids.append(request.pk)
        group = create_catalog_publication_group(
            actor=self.publisher, review_request_ids=request_ids,
        )
        self.group_id = group.pk

    def tearDown(self):
        self.settings_override.disable()
        self.tempdir.cleanup()

    def test_media_removal_and_publication_do_not_invert_owner_assignment_locks(self):
        remover_permission_locked = Event()
        allow_remover_to_continue = Event()
        publication_at_owner_lock = Event()
        outcomes = Queue()
        publication_pid_queue = Queue()
        original_permission = __import__(
            "catalog.services.media", fromlist=["has_catalog_permission"]
        ).has_catalog_permission
        original_revision_lock = ProductRevision.objects.select_for_update
        publisher_id = self.publisher.pk
        usage_id = self.usage.pk
        group_id = self.group_id

        def observe_permission(*args, **kwargs):
            result = original_permission(*args, **kwargs)
            if current_thread().name == "media-remover":
                remover_permission_locked.set()
                if not allow_remover_to_continue.wait(timeout=15):
                    raise TimeoutError("Timed out releasing media remover.")
            return result

        class PublicationLockQuerySet:
            def __init__(self, queryset):
                self.queryset = queryset

            def get(self, *args, **kwargs):
                publication_at_owner_lock.set()
                return self.queryset.get(*args, **kwargs)

        def observe_revision_lock(*args, **kwargs):
            queryset = original_revision_lock(*args, **kwargs)
            if current_thread().name == "media-publication-worker":
                return PublicationLockQuerySet(queryset)
            return queryset

        def remover_worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                actor = get_user_model().objects.get(pk=publisher_id)
                remove_catalog_media_usage(usage_id=usage_id, actor=actor)
                outcomes.put(("removed", None))
            except BaseException as exc:
                outcomes.put(("remove_error", exc))
            finally:
                close_old_connections()

        def publication_worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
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

        remover_thread = Thread(target=remover_worker, name="media-remover", daemon=True)
        publication_thread = Thread(
            target=publication_worker, name="media-publication-worker", daemon=True,
        )
        with (
            patch("catalog.services.media.has_catalog_permission", side_effect=observe_permission),
            patch.object(
                ProductRevision.objects, "select_for_update", side_effect=observe_revision_lock,
            ),
        ):
            remover_thread.start()
            try:
                self.assertTrue(
                    remover_permission_locked.wait(timeout=10),
                    "Media remover did not acquire owner/permission locks.",
                )
                publication_thread.start()
                self.assertTrue(
                    publication_at_owner_lock.wait(timeout=10),
                    "Publication did not reach the owner revision lock.",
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
                self.assertTrue(
                    publication_waiting,
                    "Publication did not block on the owner/permission lock chain.",
                )
            finally:
                allow_remover_to_continue.set()

        remover_thread.join(timeout=25)
        publication_thread.join(timeout=25)
        self.assertFalse(remover_thread.is_alive(), "Media remover deadlocked.")
        self.assertFalse(publication_thread.is_alive(), "Publication worker deadlocked.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertTrue(any(
            kind == "remove_error"
            and isinstance(error, ValidationError)
            and "frozen after review submission" in str(error)
            for kind, error in results
        ), results)
        self.assertTrue(any(kind == "published" for kind, _ in results), results)
