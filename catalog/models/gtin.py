from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class GTINIdentifier(models.Model):
    gtin14 = models.CharField(max_length=14, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="created_catalog_gtin_identifiers")

    class Meta:
        ordering = ("gtin14",)

    def clean(self):
        super().clean()
        from catalog.services.gtin import normalize_gtin
        self.gtin14 = normalize_gtin(self.gtin14)

    def save(self, *args, **kwargs):
        self.full_clean()
        if self.pk and type(self).objects.filter(pk=self.pk).exclude(gtin14=self.gtin14).exists():
            raise ValidationError("هویت GTIN پس از ایجاد قابل تغییر نیست.")
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.gtin14


class GTINChangeRequest(models.Model):
    class Action(models.TextChoices):
        ASSIGN = "ASSIGN", "تخصیص اولیه"
        REVOKE = "REVOKE", "ابطال"
        REASSIGN = "REASSIGN", "تخصیص مجدد"
        CORRECT = "CORRECT", "اصلاح تخصیص"

    class Status(models.TextChoices):
        PENDING = "PENDING", "در انتظار بررسی"
        APPROVED = "APPROVED", "تأییدشده"
        REJECTED = "REJECTED", "ردشده"
        CANCELLED = "CANCELLED", "لغوشده"

    action = models.CharField(max_length=12, choices=Action.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    identifier = models.ForeignKey(GTINIdentifier, null=True, blank=True, on_delete=models.PROTECT, related_name="change_requests")
    target_revision = models.ForeignKey("catalog.VariantPackageRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="gtin_change_requests")
    prior_assignment = models.ForeignKey("catalog.GTINAssignment", null=True, blank=True, on_delete=models.PROTECT, related_name="successor_requests")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="requested_catalog_gtin_changes")
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="reviewed_catalog_gtin_changes")
    reason = models.TextField()
    review_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(condition=Q(action__in=["ASSIGN", "REVOKE", "REASSIGN", "CORRECT"]), name="catalog_gtin_request_action_valid"),
            models.CheckConstraint(condition=Q(status__in=["PENDING", "APPROVED", "REJECTED", "CANCELLED"]), name="catalog_gtin_request_status_valid"),
            models.CheckConstraint(condition=(Q(action="ASSIGN", identifier__isnull=False, target_revision__isnull=False, prior_assignment__isnull=True) | Q(action="REVOKE", identifier__isnull=True, target_revision__isnull=True, prior_assignment__isnull=False) | Q(action="REASSIGN", identifier__isnull=False, target_revision__isnull=False, prior_assignment__isnull=False) | Q(action="CORRECT", identifier__isnull=False, target_revision__isnull=False, prior_assignment__isnull=False)), name="catalog_gtin_request_shape_valid"),
            models.CheckConstraint(condition=(Q(status="PENDING", reviewed_by__isnull=True, reviewed_at__isnull=True) | Q(status__in=["APPROVED", "REJECTED"], reviewed_by__isnull=False, reviewed_at__isnull=False) | Q(status="CANCELLED", reviewed_by__isnull=True, reviewed_at__isnull=True)), name="catalog_gtin_request_review_state_valid"),
            models.UniqueConstraint(fields=("identifier",), condition=Q(status="PENDING", identifier__isnull=False), name="catalog_gtin_pending_identifier_uniq"),
            models.UniqueConstraint(fields=("target_revision",), condition=Q(status="PENDING", target_revision__isnull=False), name="catalog_gtin_pending_target_uniq"),
            models.UniqueConstraint(fields=("prior_assignment",), condition=Q(status="PENDING", prior_assignment__isnull=False), name="catalog_gtin_pending_prior_uniq"),
        ]

    def clean(self):
        super().clean()
        if not (self.reason or "").strip():
            raise ValidationError({"reason": "ذکر دلیل درخواست الزامی است."})
        if self.action in (self.Action.ASSIGN, self.Action.REASSIGN, self.Action.CORRECT):
            if not self.identifier_id or not self.target_revision_id or self.target_revision.status != "PUBLISHED":
                raise ValidationError("درخواست GTIN باید به یک نسخه منتشرشده و دقیق بسته متصل باشد.")
        if self.reviewed_by_id and self.reviewed_by_id == self.requested_by_id:
            raise ValidationError({"reviewed_by": "تأییدکننده باید با درخواست‌دهنده متفاوت باشد."})


class GTINAssignment(models.Model):
    request = models.OneToOneField(GTINChangeRequest, on_delete=models.PROTECT, related_name="created_assignment")
    identifier = models.ForeignKey(GTINIdentifier, on_delete=models.PROTECT, related_name="assignments")
    package_revision = models.ForeignKey("catalog.VariantPackageRevision", on_delete=models.PROTECT, related_name="gtin_assignments")
    supersedes = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="superseded_by")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("سابقه تخصیص GTIN تغییرناپذیر است.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("سابقه تخصیص GTIN قابل حذف نیست.")


class GTINCurrentAssignment(models.Model):
    identifier = models.OneToOneField(GTINIdentifier, on_delete=models.PROTECT, related_name="current_assignment")
    package_revision = models.OneToOneField("catalog.VariantPackageRevision", on_delete=models.PROTECT, related_name="current_gtin_assignment")
    assignment = models.OneToOneField(GTINAssignment, on_delete=models.PROTECT, related_name="current_record")
    activated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("identifier_id",)


class GTINChangeEvent(models.Model):
    class EventType(models.TextChoices):
        REQUESTED = "REQUESTED", "ثبت درخواست"
        APPROVED = "APPROVED", "تأیید"
        REJECTED = "REJECTED", "رد"
        CANCELLED = "CANCELLED", "لغو"

    request = models.ForeignKey(GTINChangeRequest, on_delete=models.PROTECT, related_name="events")
    event_type = models.CharField(max_length=12, choices=EventType.choices)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="catalog_gtin_events")
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at", "id")

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("رویداد ممیزی GTIN تغییرناپذیر است.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("رویداد ممیزی GTIN قابل حذف نیست.")
