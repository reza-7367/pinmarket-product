import io
import tempfile
import os
import struct
import zlib
from contextlib import contextmanager
from unittest.mock import patch

from PIL import Image
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from media_assets.models import MediaAsset, MediaAssetAuditEvent, MediaDerivative
from media_assets.services import _ingest_image_asset, _review_media_asset_rights
from media_assets.storage import get_private_media_storage


def png_upload(name="sample.png"):
    buffer = io.BytesIO()
    Image.new("RGB", (64, 32), (120, 40, 200)).save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")



def oversized_png_upload(width=10000, height=5000):
    # A valid PNG header is sufficient to expose dimensions. The ingestion
    # path must reject it before attempting pixel decode or EXIF transforms.
    import binascii
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", binascii.crc32(body) & 0xffffffff)
    payload = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00"))
        + chunk(b"IEND", b"")
    )
    return SimpleUploadedFile("oversized.png", payload, content_type="image/png")


class MediaIngestionTests(TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.settings_override = override_settings(PRIVATE_MEDIA_ROOT=self.tempdir.name)
        self.settings_override.enable()
        User = get_user_model()
        self.uploader = User.objects.create_user("+989111111111", password="test-only")
        self.reviewer = User.objects.create_user("+989122222222", password="test-only")

    def tearDown(self):
        self.settings_override.disable()
        self.tempdir.cleanup()

    def test_ingestion_creates_private_quarantine_asset_and_normalized_derivative(self):
        asset = _ingest_image_asset(uploaded_file=png_upload(), actor=self.uploader)
        self.assertEqual(asset.status, MediaAsset.Status.QUARANTINED)
        self.assertEqual(asset.rights_status, MediaAsset.RightsStatus.PENDING)
        self.assertEqual(asset.detected_content_type, "image/png")
        self.assertEqual(asset.derivatives.count(), 1)
        self.assertEqual(asset.audit_events.filter(action='INGESTED').count(), 1)
        derivative = asset.derivatives.get()
        self.assertEqual(derivative.content_type, "image/webp")
        self.assertTrue(get_private_media_storage().exists(asset.storage_key))
        self.assertTrue(get_private_media_storage().exists(derivative.storage_key))
        with self.assertRaises(ValueError):
            get_private_media_storage().url(derivative.storage_key)

    def test_rights_review_requires_independent_reviewer_and_makes_asset_ready(self):
        asset = _ingest_image_asset(uploaded_file=png_upload(), actor=self.uploader)
        with self.assertRaises(ValidationError):
            _review_media_asset_rights(
                asset_id=asset.pk, reviewer=self.uploader, approved=True,
                rights_basis="user-owned", permitted_usage_scope="CATALOG",
            )
        asset = _review_media_asset_rights(
            asset_id=asset.pk, reviewer=self.reviewer, approved=True,
            rights_basis="user-owned", permitted_usage_scope="CATALOG",
            rights_evidence_reference="user-declaration:fixture",
        )
        self.assertEqual(asset.status, MediaAsset.Status.READY)
        self.assertEqual(asset.rights_status, MediaAsset.RightsStatus.APPROVED)
        self.assertEqual(asset.reviewed_by_id, self.reviewer.pk)
        self.assertEqual(asset.audit_events.filter(action='RIGHTS_APPROVED').count(), 1)

    def test_rejected_rights_review_never_makes_asset_ready(self):
        asset = _ingest_image_asset(uploaded_file=png_upload(), actor=self.uploader)
        asset = _review_media_asset_rights(
            asset_id=asset.pk, reviewer=self.reviewer, approved=False,
            rights_basis="", permitted_usage_scope="CATALOG",
            rejection_reason="No evidence",
        )
        self.assertEqual(asset.status, MediaAsset.Status.REJECTED)
        self.assertEqual(asset.rights_status, MediaAsset.RightsStatus.REJECTED)

    def test_non_image_payload_is_rejected(self):
        upload = SimpleUploadedFile("fake.png", b"not an image", content_type="image/png")
        with self.assertRaises(ValidationError):
            _ingest_image_asset(uploaded_file=upload, actor=self.uploader)


    def test_approved_rights_require_evidence_reference(self):
        asset = _ingest_image_asset(uploaded_file=png_upload(), actor=self.uploader)
        with self.assertRaises(ValidationError):
            _review_media_asset_rights(
                asset_id=asset.pk, reviewer=self.reviewer, approved=True,
                rights_basis="user-owned", permitted_usage_scope="CATALOG",
            )
        asset.refresh_from_db()
        self.assertEqual(asset.status, MediaAsset.Status.QUARANTINED)

    def test_asset_derivative_and_audit_rows_are_database_immutable(self):
        asset = _ingest_image_asset(uploaded_file=png_upload(), actor=self.uploader)
        derivative = asset.derivatives.get()
        audit = asset.audit_events.get(action="INGESTED")
        from django.db import DatabaseError, transaction
        with self.assertRaises(DatabaseError), transaction.atomic():
            MediaAsset.objects.filter(pk=asset.pk).update(original_filename="tampered.png")
        with self.assertRaises(DatabaseError), transaction.atomic():
            MediaDerivative.objects.filter(pk=derivative.pk).update(profile="tampered")
        with self.assertRaises(DatabaseError), transaction.atomic():
            MediaAssetAuditEvent.objects.filter(pk=audit.pk).update(after_status="READY")

    def test_database_rejects_direct_ready_insert(self):
        import uuid
        from django.db import DatabaseError, connection, transaction
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    f"INSERT INTO {connection.ops.quote_name(MediaAsset._meta.db_table)} "
                    "(id, storage_backend, storage_key, original_filename, declared_content_type, "
                    "detected_content_type, byte_size, sha256, width, height, status, source_kind, "
                    "rights_status, permitted_usage_scope, rights_basis, rights_evidence_reference, "
                    "attribution, uploaded_by_id, reviewed_by_id, reviewed_at, processed_at, "
                    "rejection_reason, created_at) "
                    "VALUES (%s, 'PRIVATE_FILESYSTEM', %s, '', '', 'image/webp', 10, %s, 1, 1, "
                    "'READY', 'USER_UPLOAD', 'APPROVED', 'CATALOG', 'user-owned', '', '', "
                    "%s, %s, NOW(), NOW(), '', NOW())",
                    [uuid.uuid4(), f"forged/{uuid.uuid4().hex}.webp", "a" * 64,
                     self.uploader.pk, self.reviewer.pk],
                )

    def test_oversized_image_is_rejected_before_exif_transpose(self):
        from media_assets import services
        with patch.object(services.ImageOps, "exif_transpose") as transpose:
            with self.assertRaises(ValidationError):
                _ingest_image_asset(uploaded_file=oversized_png_upload(), actor=self.uploader)
            transpose.assert_not_called()

    def test_files_are_compensated_when_atomic_exit_fails(self):
        from media_assets import services
        real_atomic = services.transaction.atomic

        @contextmanager
        def fail_on_atomic_exit(*args, **kwargs):
            # Constraint validation opens its own atomic(using=...) block.
            # Only simulate failure when the ingestion service exits its
            # outermost durable transaction; nested Django atomic blocks must
            # retain their normal behavior.
            with real_atomic(*args, **kwargs):
                yield
                if kwargs.get("durable", False):
                    raise RuntimeError("simulated commit failure")

        with patch("media_assets.services.transaction.atomic", fail_on_atomic_exit):
            with self.assertRaisesRegex(RuntimeError, "simulated commit failure"):
                _ingest_image_asset(uploaded_file=png_upload(), actor=self.uploader)

        storage = get_private_media_storage()
        self.assertEqual(MediaAsset.objects.count(), 0)
        remaining_files = [
            os.path.join(root, name)
            for root, _dirs, files in os.walk(storage.location)
            for name in files
        ]
        self.assertEqual(remaining_files, [])

