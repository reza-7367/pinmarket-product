from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class CatalogMediaUsage(models.Model):
    class Role(models.TextChoices):
        PRIMARY_IMAGE = "PRIMARY_IMAGE", "Primary image"
        GALLERY_IMAGE = "GALLERY_IMAGE", "Gallery image"
        PACKAGE_IMAGE = "PACKAGE_IMAGE", "Package image"
        DIAGRAM = "DIAGRAM", "Diagram"
        DOCUMENT = "DOCUMENT", "Document"

    media_asset = models.ForeignKey(
        "media_assets.MediaAsset", on_delete=models.PROTECT, related_name="catalog_usages"
    )
    media_derivative = models.ForeignKey(
        "media_assets.MediaDerivative", on_delete=models.PROTECT, related_name="catalog_usages"
    )
    product_revision = models.ForeignKey(
        "catalog.ProductRevision", null=True, blank=True, on_delete=models.PROTECT,
        related_name="media_usages",
    )
    product_model_revision = models.ForeignKey(
        "catalog.ProductModelRevision", null=True, blank=True, on_delete=models.PROTECT,
        related_name="media_usages",
    )
    product_variant_revision = models.ForeignKey(
        "catalog.ProductVariantRevision", null=True, blank=True, on_delete=models.PROTECT,
        related_name="media_usages",
    )
    variant_package_revision = models.ForeignKey(
        "catalog.VariantPackageRevision", null=True, blank=True, on_delete=models.PROTECT,
        related_name="media_usages",
    )
    usage_role = models.CharField(max_length=20, choices=Role.choices)
    position = models.PositiveIntegerField(default=1)
    is_primary = models.BooleanField(default=False)
    alt_text = models.CharField(max_length=500, blank=True)
    caption = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="created_catalog_media_usages",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("position", "id")
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(product_revision__isnull=False, product_model_revision__isnull=True,
                      product_variant_revision__isnull=True, variant_package_revision__isnull=True)
                    | Q(product_revision__isnull=True, product_model_revision__isnull=False,
                        product_variant_revision__isnull=True, variant_package_revision__isnull=True)
                    | Q(product_revision__isnull=True, product_model_revision__isnull=True,
                        product_variant_revision__isnull=False, variant_package_revision__isnull=True)
                    | Q(product_revision__isnull=True, product_model_revision__isnull=True,
                        product_variant_revision__isnull=True, variant_package_revision__isnull=False)
                ),
                name="catalog_media_usage_exactly_one_owner",
            ),
            models.CheckConstraint(
                condition=Q(position__gt=0),
                name="catalog_media_usage_position_positive",
            ),
            models.CheckConstraint(
                condition=Q(usage_role__in=[
                    "PRIMARY_IMAGE", "GALLERY_IMAGE", "PACKAGE_IMAGE", "DIAGRAM", "DOCUMENT",
                ]),
                name="catalog_media_usage_role_valid",
            ),
            models.UniqueConstraint(
                fields=("product_revision", "media_asset", "usage_role"),
                condition=Q(product_revision__isnull=False),
                name="catalog_media_product_asset_role_uniq",
            ),
            models.UniqueConstraint(
                fields=("product_model_revision", "media_asset", "usage_role"),
                condition=Q(product_model_revision__isnull=False),
                name="catalog_media_model_asset_role_uniq",
            ),
            models.UniqueConstraint(
                fields=("product_variant_revision", "media_asset", "usage_role"),
                condition=Q(product_variant_revision__isnull=False),
                name="catalog_media_variant_asset_role_uniq",
            ),
            models.UniqueConstraint(
                fields=("variant_package_revision", "media_asset", "usage_role"),
                condition=Q(variant_package_revision__isnull=False),
                name="catalog_media_package_asset_role_uniq",
            ),
            models.UniqueConstraint(
                fields=("product_revision", "usage_role", "position"),
                condition=Q(product_revision__isnull=False),
                name="catalog_media_product_position_uniq",
            ),
            models.UniqueConstraint(
                fields=("product_model_revision", "usage_role", "position"),
                condition=Q(product_model_revision__isnull=False),
                name="catalog_media_model_position_uniq",
            ),
            models.UniqueConstraint(
                fields=("product_variant_revision", "usage_role", "position"),
                condition=Q(product_variant_revision__isnull=False),
                name="catalog_media_variant_position_uniq",
            ),
            models.UniqueConstraint(
                fields=("variant_package_revision", "usage_role", "position"),
                condition=Q(variant_package_revision__isnull=False),
                name="catalog_media_package_position_uniq",
            ),
            models.UniqueConstraint(
                fields=("product_revision", "usage_role"),
                condition=Q(product_revision__isnull=False, is_primary=True),
                name="catalog_media_product_primary_uniq",
            ),
            models.UniqueConstraint(
                fields=("product_model_revision", "usage_role"),
                condition=Q(product_model_revision__isnull=False, is_primary=True),
                name="catalog_media_model_primary_uniq",
            ),
            models.UniqueConstraint(
                fields=("product_variant_revision", "usage_role"),
                condition=Q(product_variant_revision__isnull=False, is_primary=True),
                name="catalog_media_variant_primary_uniq",
            ),
            models.UniqueConstraint(
                fields=("variant_package_revision", "usage_role"),
                condition=Q(variant_package_revision__isnull=False, is_primary=True),
                name="catalog_media_package_primary_uniq",
            ),
        ]

    def owner_revision(self):
        for field in (
            "product_revision", "product_model_revision",
            "product_variant_revision", "variant_package_revision",
        ):
            owner = getattr(self, field)
            if owner is not None:
                return owner
        return None

    def clean(self):
        super().clean()
        owners = [
            self.product_revision_id, self.product_model_revision_id,
            self.product_variant_revision_id, self.variant_package_revision_id,
        ]
        if sum(value is not None for value in owners) != 1:
            raise ValidationError("Exactly one Catalog revision owner is required.")
        owner = self.owner_revision()
        if owner and owner.status != "DRAFT":
            raise ValidationError("Media usage can only be changed on draft Catalog revisions.")
        if owner:
            from .governance import CatalogReviewRequest
            owner_field = {
                "productrevision": "product_revision",
                "productmodelrevision": "product_model_revision",
                "productvariantrevision": "product_variant_revision",
                "variantpackagerevision": "variant_package_revision",
            }[owner._meta.model_name]
            if CatalogReviewRequest.objects.filter(**{owner_field: owner}).exists():
                raise ValidationError("Media usage is frozen after review submission.")
        if self.media_asset_id:
            asset = self.media_asset
            if (
                asset.status != "READY"
                or asset.rights_status != "APPROVED"
                or asset.permitted_usage_scope not in ("CATALOG", "BOTH")
            ):
                raise ValidationError("Media asset must be READY and rights-cleared for Catalog use.")
        if self.media_derivative_id and self.media_asset_id:
            if self.media_derivative.asset_id != self.media_asset_id:
                raise ValidationError("The derivative must belong to the selected media asset.")

    def save(self, *args, **kwargs):
        if self.pk:
            old = type(self).objects.filter(pk=self.pk).values(
                "media_asset_id", "media_derivative_id", "product_revision_id",
                "product_model_revision_id", "product_variant_revision_id",
                "variant_package_revision_id", "created_by_id",
            ).first()
            if old and any(
                old[field] != getattr(self, field)
                for field in old
            ):
                raise ValidationError("Catalog media usage ownership and asset references are immutable.")
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        owner = self.owner_revision()
        if owner is None or owner.status != "DRAFT":
            raise ValidationError("Published Catalog media usage is immutable.")
        from .governance import CatalogReviewRequest
        owner_field = {
            "productrevision": "product_revision",
            "productmodelrevision": "product_model_revision",
            "productvariantrevision": "product_variant_revision",
            "variantpackagerevision": "variant_package_revision",
        }[owner._meta.model_name]
        if CatalogReviewRequest.objects.filter(**{owner_field: owner}).exists():
            raise ValidationError("Media usage is frozen after review submission.")
        return super().delete(*args, **kwargs)

    def __str__(self):
        return f"Catalog media usage #{self.pk}"
