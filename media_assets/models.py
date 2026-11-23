import re
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class MediaAsset(models.Model):
    class Status(models.TextChoices):
        QUARANTINED = "QUARANTINED", "Quarantined"
        READY = "READY", "Ready"
        REJECTED = "REJECTED", "Rejected"

    class SourceKind(models.TextChoices):
        USER_UPLOAD = "USER_UPLOAD", "User upload"
        MANUFACTURER = "MANUFACTURER", "Manufacturer supplied"
        LICENSED_FEED = "LICENSED_FEED", "Licensed feed"
        PLATFORM_CREATED = "PLATFORM_CREATED", "Platform created"
        LEGACY_UNVERIFIED = "LEGACY_UNVERIFIED", "Legacy unverified"

    class RightsStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    class UsageScope(models.TextChoices):
        CATALOG = "CATALOG", "Catalog"
        STORE = "STORE", "Store"
        BOTH = "BOTH", "Catalog and Store"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    storage_backend = models.CharField(max_length=32, default="PRIVATE_FILESYSTEM")
    storage_key = models.CharField(max_length=512, unique=True)
    original_filename = models.CharField(max_length=255, blank=True)
    declared_content_type = models.CharField(max_length=120, blank=True)
    detected_content_type = models.CharField(max_length=120)
    byte_size = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUARANTINED)
    source_kind = models.CharField(max_length=24, choices=SourceKind.choices)
    rights_status = models.CharField(max_length=12, choices=RightsStatus.choices, default=RightsStatus.PENDING)
    permitted_usage_scope = models.CharField(max_length=8, choices=UsageScope.choices, default=UsageScope.CATALOG)
    rights_basis = models.CharField(max_length=100, blank=True)
    rights_evidence_reference = models.TextField(blank=True)
    attribution = models.TextField(blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="uploaded_media_assets"
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="reviewed_media_assets",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "id")
        constraints = [
            models.CheckConstraint(condition=Q(byte_size__gt=0), name="media_asset_byte_size_positive"),
            models.CheckConstraint(condition=Q(sha256__regex=r"^[0-9a-f]{64}$"), name="media_asset_sha256_valid"),
            models.CheckConstraint(condition=Q(detected_content_type__in=["image/jpeg", "image/png", "image/webp"]), name="media_asset_content_type_valid"),
            models.CheckConstraint(condition=Q(source_kind__in=["USER_UPLOAD", "MANUFACTURER", "LICENSED_FEED", "PLATFORM_CREATED", "LEGACY_UNVERIFIED"]), name="media_asset_source_kind_valid"),
            models.CheckConstraint(condition=Q(width__isnull=True) | Q(width__gt=0), name="media_asset_width_positive"),
            models.CheckConstraint(condition=Q(height__isnull=True) | Q(height__gt=0), name="media_asset_height_positive"),
            models.CheckConstraint(
                condition=Q(status__in=["QUARANTINED", "READY", "REJECTED"]),
                name="media_asset_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(rights_status__in=["PENDING", "APPROVED", "REJECTED"]),
                name="media_asset_rights_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(permitted_usage_scope__in=["CATALOG", "STORE", "BOTH"]),
                name="media_asset_usage_scope_valid",
            ),
        ]

    def clean(self):
        super().clean()
        if not re.fullmatch(r"[0-9a-f]{64}", self.sha256 or ""):
            raise ValidationError({"sha256": "SHA-256 must be 64 lowercase hexadecimal characters."})
        if self.status == self.Status.READY and (
            self.rights_status != self.RightsStatus.APPROVED
            or not self.reviewed_by_id
            or not self.reviewed_at
            or not self.processed_at
            or not self.rights_basis
            or not self.rights_evidence_reference
        ):
            raise ValidationError("A READY asset requires completed processing and independent rights approval.")
        if self.reviewed_by_id and self.reviewed_by_id == self.uploaded_by_id:
            raise ValidationError("The uploader cannot approve their own media rights.")

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("MediaAsset metadata is immutable; use its governed lifecycle service.")
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("MediaAsset is retained; use a separate retention-controlled deletion workflow.")

    def __str__(self):
        return f"MediaAsset {self.pk} ({self.status})"


class MediaDerivative(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    asset = models.ForeignKey(MediaAsset, on_delete=models.PROTECT, related_name="derivatives")
    profile = models.CharField(max_length=64)
    processor_version = models.CharField(max_length=32)
    storage_key = models.CharField(max_length=512, unique=True)
    content_type = models.CharField(max_length=120)
    byte_size = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("asset_id", "profile", "processor_version")
        constraints = [
            models.UniqueConstraint(
                fields=("asset", "profile", "processor_version"),
                name="media_derivative_profile_version_uniq",
            ),
            models.CheckConstraint(condition=Q(byte_size__gt=0), name="media_derivative_byte_size_positive"),
            models.CheckConstraint(condition=Q(sha256__regex=r"^[0-9a-f]{64}$"), name="media_derivative_sha256_valid"),
            models.CheckConstraint(condition=Q(content_type="image/webp"), name="media_derivative_content_type_valid"),
            models.CheckConstraint(condition=Q(width__gt=0), name="media_derivative_width_positive"),
            models.CheckConstraint(condition=Q(height__gt=0), name="media_derivative_height_positive"),
        ]

    def clean(self):
        super().clean()
        if not re.fullmatch(r"[0-9a-f]{64}", self.sha256 or ""):
            raise ValidationError({"sha256": "SHA-256 must be 64 lowercase hexadecimal characters."})

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("MediaDerivative rows are immutable.")
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("MediaDerivative rows are immutable and retained.")



class MediaAssetAuditEvent(models.Model):
    class Action(models.TextChoices):
        INGESTED = "INGESTED", "Ingested"
        RIGHTS_APPROVED = "RIGHTS_APPROVED", "Rights approved"
        RIGHTS_REJECTED = "RIGHTS_REJECTED", "Rights rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    asset = models.ForeignKey(MediaAsset, on_delete=models.PROTECT, related_name="audit_events")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="media_audit_events"
    )
    action = models.CharField(max_length=20, choices=Action.choices)
    before_status = models.CharField(max_length=16, blank=True)
    after_status = models.CharField(max_length=16)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at", "id")

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Media audit events are append-only.")
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Media audit events are append-only.")
