from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from .revisions import ImmutablePublishedRevisionMixin


class ProductRelationship(models.Model):
    """Stable identity for one semantic relationship across immutable revisions."""

    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.PROTECT, related_name="created_catalog_product_relationships",
    )
    current_published_revision = models.ForeignKey(
        "catalog.ProductRelationshipRevision", null=True, blank=True,
        on_delete=models.PROTECT, related_name="+",
    )

    class Meta:
        ordering = ("id",)
        verbose_name = "هویت رابطه محصول"
        verbose_name_plural = "هویت روابط محصولات"

    def save(self, *args, **kwargs):
        if self.pk:
            original = type(self).objects.filter(pk=self.pk).values(
                "created_at", "created_by_id",
            ).first()
            if original and (
                original["created_at"] != self.created_at
                or original["created_by_id"] != self.created_by_id
            ):
                raise ValidationError("اطلاعات هویتی رابطه محصول پس از ایجاد تغییرناپذیر است.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("هویت رابطه محصول حذف نمی‌شود؛ تاریخچه آن باید حفظ شود.")

    def __str__(self):
        return f"ProductRelationship #{self.pk}"


class ProductRelationshipRevision(ImmutablePublishedRevisionMixin):
    # Preserve creator provenance; deleting the creator is blocked while this revision exists.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.PROTECT, related_name="+",
    )

    class Type(models.TextChoices):
        REPLACEMENT = "REPLACEMENT", "جایگزین"
        COMPATIBLE_WITH = "COMPATIBLE_WITH", "سازگار با"
        SIMILAR_TO = "SIMILAR_TO", "مشابه"
        ACCESSORY_FOR = "ACCESSORY_FOR", "لوازم جانبی برای"
        RELATED_TO = "RELATED_TO", "مرتبط با"

    relationship = models.ForeignKey(
        ProductRelationship, on_delete=models.PROTECT, related_name="revisions",
    )
    relationship_type = models.CharField(max_length=24, choices=Type.choices)

    source_product = models.ForeignKey(
        "catalog.Product", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
    )
    source_product_revision = models.ForeignKey(
        "catalog.ProductRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
    )
    source_product_model = models.ForeignKey(
        "catalog.ProductModel", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
    )
    source_product_model_revision = models.ForeignKey(
        "catalog.ProductModelRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
    )
    source_product_variant = models.ForeignKey(
        "catalog.ProductVariant", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
    )
    source_product_variant_revision = models.ForeignKey(
        "catalog.ProductVariantRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
    )

    target_product = models.ForeignKey(
        "catalog.Product", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
    )
    target_product_revision = models.ForeignKey(
        "catalog.ProductRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
    )
    target_product_model = models.ForeignKey(
        "catalog.ProductModel", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
    )
    target_product_model_revision = models.ForeignKey(
        "catalog.ProductModelRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
    )
    target_product_variant = models.ForeignKey(
        "catalog.ProductVariant", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
    )
    target_product_variant_revision = models.ForeignKey(
        "catalog.ProductVariantRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
    )

    rationale = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ("relationship_id", "revision_number")
        constraints = [
            models.UniqueConstraint(
                fields=("relationship", "revision_number"),
                name="catalog_relationship_revision_number_uniq",
            ),
            models.CheckConstraint(
                condition=Q(revision_number__gt=0),
                name="catalog_relationship_revision_number_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="DRAFT", published_at__isnull=True)
                    | Q(status="PUBLISHED", published_at__isnull=False)
                ),
                name="catalog_relationship_revision_publish_ts",
            ),
            models.CheckConstraint(
                condition=Q(relationship_type__in=[
                    "REPLACEMENT", "COMPATIBLE_WITH", "SIMILAR_TO", "ACCESSORY_FOR", "RELATED_TO",
                ]),
                name="catalog_relationship_type_valid",
            ),
            models.CheckConstraint(
                condition=(
                    Q(source_product__isnull=False, source_product_revision__isnull=False,
                      source_product_model__isnull=True, source_product_model_revision__isnull=True,
                      source_product_variant__isnull=True, source_product_variant_revision__isnull=True)
                    | Q(source_product__isnull=True, source_product_revision__isnull=True,
                        source_product_model__isnull=False, source_product_model_revision__isnull=False,
                        source_product_variant__isnull=True, source_product_variant_revision__isnull=True)
                    | Q(source_product__isnull=True, source_product_revision__isnull=True,
                        source_product_model__isnull=True, source_product_model_revision__isnull=True,
                        source_product_variant__isnull=False, source_product_variant_revision__isnull=False)
                ),
                name="catalog_relationship_source_shape",
            ),
            models.CheckConstraint(
                condition=(
                    Q(target_product__isnull=False, target_product_revision__isnull=False,
                      target_product_model__isnull=True, target_product_model_revision__isnull=True,
                      target_product_variant__isnull=True, target_product_variant_revision__isnull=True)
                    | Q(target_product__isnull=True, target_product_revision__isnull=True,
                        target_product_model__isnull=False, target_product_model_revision__isnull=False,
                        target_product_variant__isnull=True, target_product_variant_revision__isnull=True)
                    | Q(target_product__isnull=True, target_product_revision__isnull=True,
                        target_product_model__isnull=True, target_product_model_revision__isnull=True,
                        target_product_variant__isnull=False, target_product_variant_revision__isnull=False)
                ),
                name="catalog_relationship_target_shape",
            ),
        ]
        indexes = [
            models.Index(fields=("relationship_type", "status"), name="catalog_rel_type_status_idx"),
        ]
        verbose_name = "نسخه رابطه محصول"
        verbose_name_plural = "نسخه‌های رابطه محصولات"

    @staticmethod
    def _endpoint_key(prefix, instance):
        if instance is None:
            return None
        for level, field in (
            ("PRODUCT", "product"), ("MODEL", "product_model"), ("VARIANT", "product_variant"),
        ):
            identity_id = getattr(instance, f"{prefix}_{field}_id")
            revision_id = getattr(instance, f"{prefix}_{field}_revision_id")
            if identity_id is not None:
                return level, identity_id, revision_id
        return None

    def clean(self):
        super().clean()
        source = self._endpoint_key("source", self)
        target = self._endpoint_key("target", self)
        if source is None or target is None:
            raise ValidationError("هر دو سر رابطه باید به یک هویت و نسخه دقیق از یک سطح کاتالوگ متصل باشند.")
        if source[:2] == target[:2]:
            raise ValidationError("رابطه نمی‌تواند به همان هویت خودش اشاره کند.")
        for prefix, endpoint in (("source", source), ("target", target)):
            level, identity_id, revision_id = endpoint
            field = {"PRODUCT": "product", "MODEL": "product_model", "VARIANT": "product_variant"}[level]
            identity = getattr(self, f"{prefix}_{field}")
            revision = getattr(self, f"{prefix}_{field}_revision")
            if identity is None or revision is None:
                raise ValidationError({f"{prefix}_{field}": "هویت و نسخه دقیق هر سر رابطه باید هم‌زمان تعیین شوند."})
            owner_field = {"PRODUCT": "product", "MODEL": "product_model", "VARIANT": "product_variant"}[level]
            if getattr(revision, f"{owner_field}_id") != identity_id:
                raise ValidationError({f"{prefix}_{field}_revision": "نسخه انتخاب‌شده متعلق به هویت مشخص‌شده نیست."})

        if self.relationship_type in {
            self.Type.COMPATIBLE_WITH, self.Type.SIMILAR_TO, self.Type.RELATED_TO,
        } and source[:2] > target[:2]:
            raise ValidationError("برای رابطه‌های دوطرفه، ترتیب دو سر باید canonical باشد.")
        if self.status == "PUBLISHED":
            for prefix, endpoint in (("source", source), ("target", target)):
                level, identity_id, revision_id = endpoint
                field = {"PRODUCT": "product", "MODEL": "product_model", "VARIANT": "product_variant"}[level]
                identity = getattr(self, f"{prefix}_{field}")
                revision = getattr(self, f"{prefix}_{field}_revision")
                if revision.status != "PUBLISHED" or identity.current_published_revision_id != revision_id:
                    raise ValidationError({f"{prefix}_{field}": "نسخه دقیق هر دو سر رابطه باید نسخه منتشرشده جاری باشد."})

    def delete(self, *args, **kwargs):
        raise ValidationError("نسخه‌های رابطه محصول حذف نمی‌شوند؛ تاریخچه باید حفظ شود.")

    def __str__(self):
        return f"Relationship #{self.relationship_id} · r{self.revision_number}"
