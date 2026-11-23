import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


class ProductCategoryAssignment(models.Model):
    """Append-only history of the authoritative Category assigned to a Product."""

    class Kind(models.TextChoices):
        INITIAL = "INITIAL", "انتساب اولیه"
        TRANSFER = "TRANSFER", "انتقال دسته‌بندی"

    product = models.ForeignKey(
        "catalog.Product", on_delete=models.PROTECT, related_name="category_assignments"
    )
    category = models.ForeignKey(
        "catalog.Category", on_delete=models.PROTECT, related_name="product_assignments"
    )
    previous_category = models.ForeignKey(
        "catalog.Category",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="outgoing_product_assignments",
    )
    transfer = models.ForeignKey(
        "catalog.ProductCategoryTransfer",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="category_assignments",
    )
    assignment_type = models.CharField(max_length=12, choices=Kind.choices)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="product_category_assignments",
    )
    event_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("product_id", "created_at", "pk")
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(assignment_type="INITIAL", previous_category__isnull=True, transfer__isnull=True)
                    | (
                        Q(assignment_type="TRANSFER", previous_category__isnull=False, transfer__isnull=False)
                        & ~Q(category=F("previous_category"))
                    )
                ),
                name="catalog_product_category_assignment_shape",
            ),
            models.UniqueConstraint(
                fields=("product",),
                condition=Q(assignment_type="INITIAL"),
                name="catalog_product_category_initial_uniq",
            ),
            models.UniqueConstraint(
                fields=("transfer",),
                condition=Q(transfer__isnull=False),
                name="catalog_product_cat_assignment_xfer_uniq",
            ),
        ]
        indexes = [
            models.Index(
                fields=("product", "created_at"),
                name="cat_prod_cat_assign_time_idx",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("تاریخچه انتساب دسته‌بندی محصول تغییرناپذیر است.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("تاریخچه انتساب دسته‌بندی محصول قابل حذف نیست.")
