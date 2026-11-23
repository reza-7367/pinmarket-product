import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class CatalogPublicationGroup(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "پیش‌نویس"
        PUBLISHED = "PUBLISHED", "منتشرشده"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_catalog_publication_groups",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(status="DRAFT", published_at__isnull=True)
                    | models.Q(status="PUBLISHED", published_at__isnull=False)
                ),
                name="catalog_publication_group_status_timestamp",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            original = type(self).objects.filter(pk=self.pk).values(
                "public_id", "created_by_id", "created_at", "status", "published_at"
            ).first()
            if original and (
                original["public_id"] != self.public_id
                or original["created_by_id"] != self.created_by_id
                or original["created_at"] != self.created_at
            ):
                raise ValidationError("هویت گروه انتشار پس از ایجاد قابل تغییر نیست.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("گروه انتشار قابل حذف نیست.")


class CatalogPublicationGroupMember(models.Model):
    group = models.ForeignKey(
        CatalogPublicationGroup,
        on_delete=models.PROTECT,
        related_name="members",
    )
    review_request = models.OneToOneField(
        "catalog.CatalogReviewRequest",
        on_delete=models.PROTECT,
        related_name="publication_group_member",
    )
    position = models.PositiveIntegerField()

    class Meta:
        ordering = ("position", "id")
        constraints = [
            models.UniqueConstraint(
                fields=("group", "position"),
                name="catalog_publication_group_position_uniq",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            original = type(self).objects.filter(pk=self.pk).values(
                "group_id", "review_request_id", "position"
            ).first()
            if original and any(
                original[field] != getattr(self, field)
                for field in ("group_id", "review_request_id", "position")
            ):
                raise ValidationError("عضویت گروه انتشار پس از ایجاد قابل تغییر نیست.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("عضویت گروه انتشار قابل حذف نیست.")
