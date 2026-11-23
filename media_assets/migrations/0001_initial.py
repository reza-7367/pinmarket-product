import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION media_asset_integrity_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    review_context text;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF current_setting('pinmarket.media_processing_asset_id', true) IS DISTINCT FROM NEW.id::text
           OR NEW.storage_backend <> 'PRIVATE_FILESYSTEM'
           OR NEW.storage_key !~ ('^quarantine/' || replace(NEW.id::text, '-', '') || '/original[.](jpg|png|webp)$')
           OR NEW.status <> 'QUARANTINED'
           OR NEW.rights_status <> 'PENDING'
           OR NEW.reviewed_by_id IS NOT NULL
           OR NEW.reviewed_at IS NOT NULL THEN
            RAISE EXCEPTION 'Media assets must enter through private quarantine and pending rights review';
        END IF;
        RETURN NEW;
    END IF;

    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Media assets are retained; use the retention workflow';
    END IF;

    review_context := current_setting('pinmarket.media_asset_review_id', true);
    IF review_context IS DISTINCT FROM OLD.id::text
       OR OLD.status <> 'QUARANTINED'
       OR NEW.status NOT IN ('READY', 'REJECTED')
       OR NEW.reviewed_by_id IS NULL
       OR NEW.reviewed_by_id = OLD.uploaded_by_id
       OR NEW.reviewed_at IS NULL THEN
        RAISE EXCEPTION 'Media asset state transitions require an independent rights-review service context';
    END IF;

    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.storage_backend IS DISTINCT FROM OLD.storage_backend
       OR NEW.storage_key IS DISTINCT FROM OLD.storage_key
       OR NEW.original_filename IS DISTINCT FROM OLD.original_filename
       OR NEW.declared_content_type IS DISTINCT FROM OLD.declared_content_type
       OR NEW.detected_content_type IS DISTINCT FROM OLD.detected_content_type
       OR NEW.byte_size IS DISTINCT FROM OLD.byte_size
       OR NEW.sha256 IS DISTINCT FROM OLD.sha256
       OR NEW.width IS DISTINCT FROM OLD.width
       OR NEW.height IS DISTINCT FROM OLD.height
       OR NEW.source_kind IS DISTINCT FROM OLD.source_kind
       OR NEW.uploaded_by_id IS DISTINCT FROM OLD.uploaded_by_id
       OR NEW.processed_at IS DISTINCT FROM OLD.processed_at
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Media asset storage and processing metadata are immutable';
    END IF;

    IF NEW.status = 'READY' THEN
        IF NEW.rights_status <> 'APPROVED'
           OR NEW.rights_basis = ''
           OR NEW.rights_evidence_reference = ''
           OR NOT EXISTS (SELECT 1 FROM media_assets_mediaderivative d WHERE d.asset_id = OLD.id) THEN
            RAISE EXCEPTION 'READY media requires approved rights, a rights basis and a processed derivative';
        END IF;
    ELSIF NEW.rights_status <> 'REJECTED' THEN
        RAISE EXCEPTION 'Rejected media must carry rejected rights status';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER media_asset_integrity_guard
BEFORE INSERT OR UPDATE OR DELETE ON media_assets_mediaasset
FOR EACH ROW EXECUTE FUNCTION media_asset_integrity_guard_fn();


CREATE OR REPLACE FUNCTION media_derivative_integrity_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    processing_context text;
    asset_status varchar(16);
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Media derivatives are immutable and retained';
    END IF;
    processing_context := current_setting('pinmarket.media_processing_asset_id', true);
    SELECT status INTO asset_status FROM media_assets_mediaasset WHERE id = NEW.asset_id FOR UPDATE;
    IF processing_context IS DISTINCT FROM NEW.asset_id::text
       OR asset_status IS DISTINCT FROM 'QUARANTINED'
       OR NEW.storage_key !~ ('^quarantine/' || replace(NEW.asset_id::text, '-', '') || '/[a-z0-9-]+[.]webp$')
       OR NEW.content_type <> 'image/webp' THEN
        RAISE EXCEPTION 'Media derivative creation requires the exact private processing context';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER media_derivative_integrity_guard
BEFORE INSERT OR UPDATE OR DELETE ON media_assets_mediaderivative
FOR EACH ROW EXECUTE FUNCTION media_derivative_integrity_guard_fn();


CREATE OR REPLACE FUNCTION media_asset_audit_event_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $media_audit$
DECLARE
    processing_context text;
    review_context text;
    uploader_id bigint;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Media audit events are append-only';
    END IF;
    SELECT uploaded_by_id INTO uploader_id
      FROM media_assets_mediaasset WHERE id = NEW.asset_id;
    processing_context := current_setting('pinmarket.media_processing_asset_id', true);
    review_context := current_setting('pinmarket.media_asset_review_id', true);
    IF NEW.action = 'INGESTED' THEN
        IF processing_context IS DISTINCT FROM NEW.asset_id::text
           OR NEW.actor_id IS DISTINCT FROM uploader_id
           OR NEW.before_status <> ''
           OR NEW.after_status <> 'QUARANTINED' THEN
            RAISE EXCEPTION 'Media ingestion audit requires the exact processing context';
        END IF;
    ELSIF NEW.action = 'RIGHTS_APPROVED' THEN
        IF review_context IS DISTINCT FROM NEW.asset_id::text
           OR NEW.actor_id = uploader_id
           OR NEW.before_status <> 'QUARANTINED'
           OR NEW.after_status <> 'READY' THEN
            RAISE EXCEPTION 'Rights approval audit requires an independent reviewer context';
        END IF;
    ELSIF NEW.action = 'RIGHTS_REJECTED' THEN
        IF review_context IS DISTINCT FROM NEW.asset_id::text
           OR NEW.actor_id = uploader_id
           OR NEW.before_status <> 'QUARANTINED'
           OR NEW.after_status <> 'REJECTED' THEN
            RAISE EXCEPTION 'Rights rejection audit requires an independent reviewer context';
        END IF;
    ELSE
        RAISE EXCEPTION 'Unsupported media audit action';
    END IF;
    RETURN NEW;
END;
$media_audit$;

CREATE TRIGGER media_asset_audit_event_guard
BEFORE INSERT OR UPDATE OR DELETE ON media_assets_mediaassetauditevent
FOR EACH ROW EXECUTE FUNCTION media_asset_audit_event_guard_fn();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS media_asset_audit_event_guard ON media_assets_mediaassetauditevent;
DROP FUNCTION IF EXISTS media_asset_audit_event_guard_fn();
DROP TRIGGER IF EXISTS media_derivative_integrity_guard ON media_assets_mediaderivative;
DROP FUNCTION IF EXISTS media_derivative_integrity_guard_fn();
DROP TRIGGER IF EXISTS media_asset_integrity_guard ON media_assets_mediaasset;
DROP FUNCTION IF EXISTS media_asset_integrity_guard_fn();
"""


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="MediaAsset",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("storage_backend", models.CharField(default="PRIVATE_FILESYSTEM", max_length=32)),
                ("storage_key", models.CharField(max_length=512, unique=True)),
                ("original_filename", models.CharField(blank=True, max_length=255)),
                ("declared_content_type", models.CharField(blank=True, max_length=120)),
                ("detected_content_type", models.CharField(max_length=120)),
                ("byte_size", models.PositiveBigIntegerField()),
                ("sha256", models.CharField(max_length=64)),
                ("width", models.PositiveIntegerField(blank=True, null=True)),
                ("height", models.PositiveIntegerField(blank=True, null=True)),
                ("status", models.CharField(choices=[("QUARANTINED", "Quarantined"), ("READY", "Ready"), ("REJECTED", "Rejected")], default="QUARANTINED", max_length=16)),
                ("source_kind", models.CharField(choices=[("USER_UPLOAD", "User upload"), ("MANUFACTURER", "Manufacturer supplied"), ("LICENSED_FEED", "Licensed feed"), ("PLATFORM_CREATED", "Platform created"), ("LEGACY_UNVERIFIED", "Legacy unverified")], max_length=24)),
                ("rights_status", models.CharField(choices=[("PENDING", "Pending"), ("APPROVED", "Approved"), ("REJECTED", "Rejected")], default="PENDING", max_length=12)),
                ("permitted_usage_scope", models.CharField(choices=[("CATALOG", "Catalog"), ("STORE", "Store"), ("BOTH", "Catalog and Store")], default="CATALOG", max_length=8)),
                ("rights_basis", models.CharField(blank=True, max_length=100)),
                ("rights_evidence_reference", models.TextField(blank=True)),
                ("attribution", models.TextField(blank=True)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("processed_at", models.DateTimeField(blank=True, null=True)),
                ("rejection_reason", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("reviewed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="reviewed_media_assets", to=settings.AUTH_USER_MODEL)),
                ("uploaded_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="uploaded_media_assets", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ("-created_at", "id")},
        ),
        migrations.CreateModel(
            name="MediaDerivative",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("profile", models.CharField(max_length=64)),
                ("processor_version", models.CharField(max_length=32)),
                ("storage_key", models.CharField(max_length=512, unique=True)),
                ("content_type", models.CharField(max_length=120)),
                ("byte_size", models.PositiveBigIntegerField()),
                ("sha256", models.CharField(max_length=64)),
                ("width", models.PositiveIntegerField(blank=True, null=True)),
                ("height", models.PositiveIntegerField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("asset", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="derivatives", to="media_assets.mediaasset")),
            ],
            options={"ordering": ("asset_id", "profile", "processor_version")},
        ),
        migrations.CreateModel(
            name="MediaAssetAuditEvent",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("action", models.CharField(choices=[("INGESTED", "Ingested"), ("RIGHTS_APPROVED", "Rights approved"), ("RIGHTS_REJECTED", "Rights rejected")], max_length=20)),
                ("before_status", models.CharField(blank=True, max_length=16)),
                ("after_status", models.CharField(max_length=16)),
                ("details", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="media_audit_events", to=settings.AUTH_USER_MODEL)),
                ("asset", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="audit_events", to="media_assets.mediaasset")),
            ],
            options={"ordering": ("created_at", "id")},
        ),
        migrations.AddConstraint(
            model_name="mediaasset",
            constraint=models.CheckConstraint(condition=models.Q(("byte_size__gt", 0)), name="media_asset_byte_size_positive"),
        ),
        migrations.AddConstraint(
            model_name="mediaasset",
            constraint=models.CheckConstraint(condition=models.Q(("status__in", ["QUARANTINED", "READY", "REJECTED"])), name="media_asset_status_valid"),
        ),
        migrations.AddConstraint(
            model_name="mediaasset",
            constraint=models.CheckConstraint(condition=models.Q(("rights_status__in", ["PENDING", "APPROVED", "REJECTED"])), name="media_asset_rights_status_valid"),
        ),
        migrations.AddConstraint(
            model_name="mediaasset",
            constraint=models.CheckConstraint(condition=models.Q(("permitted_usage_scope__in", ["CATALOG", "STORE", "BOTH"])), name="media_asset_usage_scope_valid"),
        ),
        migrations.AddConstraint(
            model_name="mediaderivative",
            constraint=models.UniqueConstraint(fields=("asset", "profile", "processor_version"), name="media_derivative_profile_version_uniq"),
        ),
        migrations.AddConstraint(
            model_name="mediaderivative",
            constraint=models.CheckConstraint(condition=models.Q(("byte_size__gt", 0)), name="media_derivative_byte_size_positive"),
        ),

        migrations.AddConstraint(
            model_name="mediaasset",
            constraint=models.CheckConstraint(condition=models.Q(("sha256__regex", r"^[0-9a-f]{64}$")), name="media_asset_sha256_valid"),
        ),
        migrations.AddConstraint(
            model_name="mediaasset",
            constraint=models.CheckConstraint(condition=models.Q(("detected_content_type__in", ["image/jpeg", "image/png", "image/webp"])), name="media_asset_content_type_valid"),
        ),
        migrations.AddConstraint(
            model_name="mediaasset",
            constraint=models.CheckConstraint(condition=models.Q(("source_kind__in", ["USER_UPLOAD", "MANUFACTURER", "LICENSED_FEED", "PLATFORM_CREATED", "LEGACY_UNVERIFIED"])), name="media_asset_source_kind_valid"),
        ),
        migrations.AddConstraint(
            model_name="mediaasset",
            constraint=models.CheckConstraint(condition=models.Q(("width__isnull", True)) | models.Q(("width__gt", 0)), name="media_asset_width_positive"),
        ),
        migrations.AddConstraint(
            model_name="mediaasset",
            constraint=models.CheckConstraint(condition=models.Q(("height__isnull", True)) | models.Q(("height__gt", 0)), name="media_asset_height_positive"),
        ),

        migrations.AddConstraint(
            model_name="mediaderivative",
            constraint=models.CheckConstraint(condition=models.Q(("sha256__regex", r"^[0-9a-f]{64}$")), name="media_derivative_sha256_valid"),
        ),
        migrations.AddConstraint(
            model_name="mediaderivative",
            constraint=models.CheckConstraint(condition=models.Q(("content_type", "image/webp")), name="media_derivative_content_type_valid"),
        ),
        migrations.AddConstraint(
            model_name="mediaderivative",
            constraint=models.CheckConstraint(condition=models.Q(("width__gt", 0)), name="media_derivative_width_positive"),
        ),
        migrations.AddConstraint(
            model_name="mediaderivative",
            constraint=models.CheckConstraint(condition=models.Q(("height__gt", 0)), name="media_derivative_height_positive"),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
