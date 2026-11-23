import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class ProductCategoryTransfer(models.Model):
    """Governed, two-sided request to change a Product's authoritative Category."""

    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "ارسال‌شده"
        APPROVED = "APPROVED", "تأییدشده"
        REJECTED = "REJECTED", "ردشده"
        STALE = "STALE", "منقضی به‌علت تغییر مبدأ"
        COMMITTED = "COMMITTED", "اعمال‌شده"

    operation_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.PROTECT, related_name="category_transfers"
    )
    source_category = models.ForeignKey(
        "catalog.Category", on_delete=models.PROTECT, related_name="outgoing_category_transfers"
    )
    target_category = models.ForeignKey(
        "catalog.Category", on_delete=models.PROTECT, related_name="incoming_category_transfers"
    )
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submitted_product_category_transfers"
    )
    reason = models.TextField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SUBMITTED)
    submitted_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    committed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-submitted_at", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=~Q(source_category= models.F("target_category")),
                name="catalog_product_category_transfer_distinct",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="SUBMITTED", decided_at__isnull=True, committed_at__isnull=True)
                    | Q(status__in=["APPROVED", "REJECTED", "STALE"], decided_at__isnull=False, committed_at__isnull=True)
                    | Q(status="COMMITTED", decided_at__isnull=False, committed_at__isnull=False)
                ),
                name="catalog_product_category_transfer_timestamps",
            ),
            models.UniqueConstraint(
                fields=("product",),
                condition=Q(status__in=["SUBMITTED", "APPROVED"]),
                name="catalog_product_category_transfer_open_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=("product", "status"), name="cat_prod_cat_xfer_status_idx"),
            models.Index(fields=("source_category", "status"), name="catalog_cat_xfer_source_idx"),
            models.Index(fields=("target_category", "status"), name="catalog_cat_xfer_target_idx"),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("درخواست انتقال دسته‌بندی فقط از مسیر حاکمیتی قابل تغییر است.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("درخواست انتقال دسته‌بندی حذف نمی‌شود.")


class ProductCategoryTransferDecision(models.Model):
    class Side(models.TextChoices):
        SOURCE = "SOURCE", "مبدأ"
        TARGET = "TARGET", "مقصد"

    class Decision(models.TextChoices):
        APPROVE = "APPROVE", "تأیید"
        REJECT = "REJECT", "رد"

    transfer = models.ForeignKey(
        ProductCategoryTransfer, on_delete=models.PROTECT, related_name="decisions"
    )
    side = models.CharField(max_length=6, choices=Side.choices)
    decision = models.CharField(max_length=7, choices=Decision.choices)
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="product_category_transfer_decisions"
    )
    authority_assignment = models.ForeignKey(
        "catalog.CatalogRoleAssignment", on_delete=models.PROTECT, related_name="product_category_transfer_decisions"
    )
    authority_scope = models.ForeignKey(
        "catalog.CatalogScope", on_delete=models.PROTECT, related_name="product_category_transfer_decisions"
    )
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("transfer_id", "side", "pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(side__in=["SOURCE", "TARGET"], decision__in=["APPROVE", "REJECT"]),
                name="catalog_product_cat_xfer_decision_valid",
            ),
            models.UniqueConstraint(fields=("transfer", "side"), name="catalog_product_cat_xfer_side_uniq"),
            models.UniqueConstraint(fields=("transfer", "reviewer"), name="catalog_product_cat_xfer_reviewer_uniq"),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("تصمیم انتقال دسته‌بندی تغییرناپذیر است.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("تصمیم انتقال دسته‌بندی قابل حذف نیست.")
