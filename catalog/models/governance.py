from contextlib import contextmanager
from contextvars import ContextVar
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection, models
from django.db.models import Q


_catalog_assignment_write_allowed = ContextVar("catalog_assignment_write_allowed", default=False)
_catalog_scope_write_allowed = ContextVar("catalog_scope_write_allowed", default=False)


@contextmanager
def catalog_assignment_write():
    token = _catalog_assignment_write_allowed.set(True)
    previous_marker = None
    try:
        # The PostgreSQL trigger also checks this transaction-local marker so
        # bulk_create/raw INSERT cannot bypass the service-only write boundary.
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT current_setting('pinmarket.catalog_assignment_write', true)"
                )
                previous_marker = cursor.fetchone()[0] or ""
                cursor.execute(
                    "SELECT set_config('pinmarket.catalog_assignment_write', 'on', true)"
                )
        yield
    finally:
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT set_config('pinmarket.catalog_assignment_write', %s, true)",
                    [previous_marker or ""],
                )
        _catalog_assignment_write_allowed.reset(token)


@contextmanager
def catalog_scope_write():
    token = _catalog_scope_write_allowed.set(True)
    try:
        yield
    finally:
        _catalog_scope_write_allowed.reset(token)


class CatalogRole(models.TextChoices):
    ADMIN = "CATALOG_ADMIN", "مدیر کاتالوگ"
    EDITOR = "CATALOG_EDITOR", "ویرایشگر کاتالوگ"
    REVIEWER = "CATALOG_REVIEWER", "بازبین کاتالوگ"
    VIEWER = "CATALOG_VIEWER", "مشاهده‌گر کاتالوگ"


class CatalogScopeType(models.TextChoices):
    GLOBAL = "GLOBAL", "سراسری"
    CATEGORY = "CATEGORY", "دسته‌بندی"
    ENTITY = "ENTITY", "هویت مشخص"


class CatalogScope(models.Model):
    scope_type = models.CharField(max_length=12, choices=CatalogScopeType.choices)
    category = models.ForeignKey("catalog.Category", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    product = models.ForeignKey("catalog.Product", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    product_model = models.ForeignKey("catalog.ProductModel", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    product_variant = models.ForeignKey("catalog.ProductVariant", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    attribute_definition = models.ForeignKey("catalog.AttributeDefinition", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    attribute_choice = models.ForeignKey("catalog.AttributeChoice", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    brand = models.ForeignKey("catalog.Brand", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    variant_package = models.ForeignKey("catalog.VariantPackage", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    product_relationship = models.ForeignKey("catalog.ProductRelationship", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(scope_type="GLOBAL", category__isnull=True, product__isnull=True, product_model__isnull=True,
                      product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True,
                      brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
                    | Q(scope_type="CATEGORY", category__isnull=False, product__isnull=True, product_model__isnull=True,
                        product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True,
                        brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
                    | Q(scope_type="ENTITY", category__isnull=False, product__isnull=True, product_model__isnull=True,
                        product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True,
                        brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
                    | Q(scope_type="ENTITY", category__isnull=True, product__isnull=False, product_model__isnull=True,
                        product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True,
                        brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
                    | Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=False,
                        product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True,
                        brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
                    | Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True,
                        product_variant__isnull=False, attribute_definition__isnull=True, attribute_choice__isnull=True,
                        brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
                    | Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True,
                        product_variant__isnull=True, attribute_definition__isnull=False, attribute_choice__isnull=True,
                        brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
                    | Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True,
                        product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=False,
                        brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
                    | Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True,
                        product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True,
                        brand__isnull=False, variant_package__isnull=True, product_relationship__isnull=True)
                    | Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True,
                        product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True,
                        brand__isnull=True, variant_package__isnull=False, product_relationship__isnull=True)
                    | Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True,
                        product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True,
                        brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=False)
                ),
                name="catalog_scope_shape_valid",
            ),
            models.UniqueConstraint(fields=("scope_type",), condition=Q(scope_type="GLOBAL"), name="catalog_global_scope_uniq"),
            models.UniqueConstraint(fields=("scope_type", "category"), condition=Q(category__isnull=False), name="catalog_category_scope_uniq"),
            models.UniqueConstraint(fields=("scope_type", "product"), condition=Q(product__isnull=False), name="catalog_product_scope_uniq"),
            models.UniqueConstraint(fields=("scope_type", "product_model"), condition=Q(product_model__isnull=False), name="catalog_product_model_scope_uniq"),
            models.UniqueConstraint(fields=("scope_type", "product_variant"), condition=Q(product_variant__isnull=False), name="catalog_product_variant_scope_uniq"),
            models.UniqueConstraint(fields=("scope_type", "attribute_definition"), condition=Q(attribute_definition__isnull=False), name="catalog_attribute_scope_uniq"),
            models.UniqueConstraint(fields=("scope_type", "attribute_choice"), condition=Q(attribute_choice__isnull=False), name="catalog_attribute_choice_scope_uniq"),
            models.UniqueConstraint(fields=("scope_type", "brand"), condition=Q(brand__isnull=False), name="catalog_brand_scope_uniq"),
            models.UniqueConstraint(fields=("scope_type", "variant_package"), condition=Q(variant_package__isnull=False), name="catalog_variant_package_scope_uniq"),
            models.UniqueConstraint(fields=("scope_type", "product_relationship"), condition=Q(product_relationship__isnull=False), name="catalog_relationship_scope_uniq"),
        ]
        ordering = ("scope_type", "id")

    def clean(self):
        super().clean()
        targets = (
            self.category_id, self.product_id, self.product_model_id, self.product_variant_id,
            self.attribute_definition_id, self.attribute_choice_id, self.brand_id, self.variant_package_id, self.product_relationship_id,
        )
        count = sum(value is not None for value in targets)
        if self.scope_type == CatalogScopeType.GLOBAL and count != 0:
            raise ValidationError("دامنه GLOBAL نباید هدف داشته باشد.")
        if self.scope_type == CatalogScopeType.CATEGORY and (
            self.category_id is None or count != 1
        ):
            raise ValidationError("دامنه CATEGORY باید دقیقاً یک دسته‌بندی داشته باشد.")
        if self.scope_type == CatalogScopeType.ENTITY and count != 1:
            raise ValidationError("دامنه ENTITY باید دقیقاً یک هویت مشخص داشته باشد.")
        if self.scope_type not in CatalogScopeType.values:
            raise ValidationError({"scope_type": "نوع دامنه معتبر نیست."})

    def save(self, *args, **kwargs):
        if not _catalog_scope_write_allowed.get():
            raise ValidationError("ایجاد دامنه کاتالوگ فقط از سرویس مجاز مدیریت مجوزها انجام می‌شود.")
        if self.pk:
            raise ValidationError("دامنه کاتالوگ پس از ایجاد تغییرناپذیر است.")
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("دامنه کاتالوگ حذف نمی‌شود؛ دسترسی‌ها را لغو کنید.")


class CatalogPermission(models.Model):
    code = models.CharField(max_length=64, unique=True)
    label = models.CharField(max_length=120)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ("code",)

    def __str__(self):
        return self.code


class CatalogRolePermission(models.Model):
    role = models.CharField(max_length=24, choices=CatalogRole.choices)
    permission = models.ForeignKey(CatalogPermission, on_delete=models.PROTECT, related_name="role_bindings")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("role", "permission"), name="catalog_role_permission_uniq"),
            models.CheckConstraint(condition=Q(role__in=CatalogRole.values), name="catalog_role_permission_role_valid"),
        ]
        ordering = ("role", "permission__code")


class CatalogRoleAssignment(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="catalog_role_assignments")
    role = models.CharField(max_length=24, choices=CatalogRole.choices)
    scope = models.ForeignKey(CatalogScope, on_delete=models.PROTECT, related_name="assignments")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="created_catalog_role_assignments",
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="revoked_catalog_role_assignments",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("user", "role", "scope"), condition=Q(is_active=True), name="catalog_user_role_scope_uniq"),
            models.CheckConstraint(
                condition=(Q(is_active=True, revoked_at__isnull=True, revoked_by__isnull=True)
                           | Q(is_active=False, revoked_at__isnull=False)),
                name="catalog_role_assignment_revocation_consistent",
            ),
            models.CheckConstraint(condition=Q(role__in=CatalogRole.values), name="catalog_role_assignment_role_valid"),
        ]
        ordering = ("user_id", "role", "scope_id")

    def save(self, *args, **kwargs):
        if not _catalog_assignment_write_allowed.get():
            raise ValidationError("انتساب نقش فقط از سرویس مجاز مدیریت مجوزها قابل تغییر است.")
        if self.pk:
            original = type(self).objects.filter(pk=self.pk).values(
                "user_id", "role", "scope_id", "created_by_id", "created_at",
                "is_active", "revoked_at", "revoked_by_id",
            ).first()
            if original:
                immutable_fields = ("user_id", "role", "scope_id", "created_by_id", "created_at")
                if any(original[field] != getattr(self, field) for field in immutable_fields):
                    raise ValidationError("هویت و دامنه انتساب نقش پس از ایجاد قابل تغییر نیست.")
                if not original["is_active"]:
                    raise ValidationError("انتساب نقش لغوشده قابل فعال‌سازی یا ویرایش مجدد نیست.")
                if self.is_active and (
                    self.revoked_at is not None or self.revoked_by_id is not None
                ):
                    raise ValidationError("اطلاعات لغو فقط همراه با لغو انتساب ثبت می‌شود.")
                if not self.is_active and self.revoked_at is None:
                    raise ValidationError("لغو انتساب نقش باید زمان لغو داشته باشد.")
        return super().save(*args, **kwargs)

    def revoke(self, *, actor, at=None):
        from django.utils import timezone
        if not _catalog_assignment_write_allowed.get():
            raise ValidationError("لغو نقش فقط از سرویس مجاز مدیریت مجوزها انجام می‌شود.")
        if not self.is_active:
            return False
        self.is_active = False
        self.revoked_at = at or timezone.now()
        self.revoked_by = actor
        self.save(update_fields=("is_active", "revoked_at", "revoked_by"))
        return True


class CatalogAuditEvent(models.Model):
    """Append-only catalog governance/domain audit record; IDs are historical references, not mutable FKs."""
    event_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="catalog_audit_events",
    )
    action = models.CharField(max_length=64)
    entity_type = models.CharField(max_length=48)
    entity_id = models.PositiveBigIntegerField()
    revision_type = models.CharField(max_length=48, blank=True)
    revision_id = models.PositiveBigIntegerField(null=True, blank=True)
    before_state = models.JSONField(null=True, blank=True)
    after_state = models.JSONField(null=True, blank=True)
    reason = models.TextField(blank=True)
    correlation_id = models.UUIDField()
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("occurred_at", "id")
        indexes = [
            models.Index(fields=("entity_type", "entity_id", "occurred_at"), name="catalog_audit_entity_time_idx"),
            models.Index(fields=("actor", "occurred_at"), name="catalog_audit_actor_time_idx"),
            models.Index(fields=("action", "occurred_at"), name="catalog_audit_action_time_idx"),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("رویداد ممیزی کاتالوگ تغییرناپذیر است.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("رویداد ممیزی کاتالوگ قابل حذف نیست.")


class CatalogOutboxEvent(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "در انتظار"
        PROCESSING = "PROCESSING", "در حال پردازش"
        DELIVERED = "DELIVERED", "تحویل‌شده"
        DEAD = "DEAD", "متوقف‌شده"

    event_id = models.UUIDField(unique=True)
    event_type = models.CharField(max_length=96)
    aggregate_type = models.CharField(max_length=48)
    aggregate_id = models.PositiveBigIntegerField()
    schema_version = models.PositiveSmallIntegerField(default=1)
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    attempt_count = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField()
    delivered_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at", "id")
        indexes = [
            models.Index(fields=("status", "next_attempt_at", "created_at"), name="catalog_outbox_ready_idx"),
            models.Index(fields=("aggregate_type", "aggregate_id", "created_at"), name="catalog_outbox_aggregate_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(status__in=["PENDING", "PROCESSING", "DELIVERED", "DEAD"]), name="catalog_outbox_status_valid"),
            models.CheckConstraint(condition=models.Q(attempt_count__gte=0), name="catalog_outbox_attempt_nonnegative"),
            models.CheckConstraint(
                condition=(
                    models.Q(("status", "DELIVERED"), ("delivered_at__isnull", False))
                    | models.Q(("status__in", ["PENDING", "PROCESSING", "DEAD"]), ("delivered_at__isnull", True))
                ),
                name="catalog_outbox_delivery_state_consistent",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("رویداد Outbox فقط از سرویس تحویل قابل تغییر است.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("رویداد Outbox حذف نمی‌شود.")


class CatalogReviewRequest(models.Model):
    class Action(models.TextChoices):
        PUBLISH = "PUBLISH", "انتشار"
        RETIRE = "RETIRE", "بازنشسته‌سازی"
        MERGE = "MERGE", "ادغام"
        RECOVER = "RECOVER", "بازیابی"

    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "ارسال‌شده"
        IN_REVIEW = "IN_REVIEW", "در حال بررسی"
        APPROVED = "APPROVED", "تأییدشده"
        REJECTED = "REJECTED", "ردشده"
        WITHDRAWN = "WITHDRAWN", "پس‌گرفته‌شده"
        PUBLISHED = "PUBLISHED", "منتشرشده"
        APPLIED = "APPLIED", "اجراشده"

    category_revision = models.ForeignKey("catalog.CategoryRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="review_requests")
    product_revision = models.ForeignKey("catalog.ProductRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="review_requests")
    product_model_revision = models.ForeignKey("catalog.ProductModelRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="review_requests")
    product_variant_revision = models.ForeignKey("catalog.ProductVariantRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="review_requests")
    attribute_definition_revision = models.ForeignKey("catalog.AttributeDefinitionRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="review_requests")
    attribute_choice_revision = models.ForeignKey("catalog.AttributeChoiceRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="review_requests")
    brand_revision = models.ForeignKey("catalog.BrandRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="review_requests")
    variant_package_revision = models.ForeignKey("catalog.VariantPackageRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="review_requests")
    product_relationship_revision = models.ForeignKey("catalog.ProductRelationshipRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="review_requests")
    product_identity = models.ForeignKey("catalog.Product", null=True, blank=True, on_delete=models.PROTECT, related_name="lifecycle_review_requests")
    product_model_identity = models.ForeignKey("catalog.ProductModel", null=True, blank=True, on_delete=models.PROTECT, related_name="lifecycle_review_requests")
    product_variant_identity = models.ForeignKey("catalog.ProductVariant", null=True, blank=True, on_delete=models.PROTECT, related_name="lifecycle_review_requests")
    action = models.CharField(max_length=12, choices=Action.choices, default=Action.PUBLISH)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SUBMITTED)
    submitter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submitted_catalog_reviews")
    reason = models.TextField()
    required_approvals = models.PositiveSmallIntegerField(default=1)
    submitted_at = models.DateTimeField()
    decided_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-submitted_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(category_revision__isnull=False, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    | Q(category_revision__isnull=True, product_revision__isnull=False, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=False, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=False, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=False, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=False, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=False, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=False, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=False, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=False, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=False, product_variant_identity__isnull=True)
                    | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=False)
                ),
                name="catalog_review_exactly_one_target",
            ),
            models.CheckConstraint(condition=Q(required_approvals__in=[1, 2]), name="catalog_review_approval_count_valid"),
            models.CheckConstraint(condition=Q(action__in=["PUBLISH", "RETIRE", "MERGE", "RECOVER"]), name="catalog_review_action_valid"),
            models.CheckConstraint(condition=(Q(action="PUBLISH") | Q(action__in=["RETIRE", "MERGE", "RECOVER"], required_approvals=2)), name="catalog_review_sensitive_two_person"),
            models.CheckConstraint(
                condition=(
                    Q(action__in=["PUBLISH", "MERGE"], product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    | Q(action__in=["RETIRE", "RECOVER"], category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True)
                ),
                name="catalog_review_action_target_valid",
            ),
            models.UniqueConstraint(fields=("category_revision",), condition=Q(category_revision__isnull=False), name="catalog_review_category_uniq"),
            models.UniqueConstraint(fields=("product_revision",), condition=Q(product_revision__isnull=False), name="catalog_review_product_uniq"),
            models.UniqueConstraint(fields=("product_model_revision",), condition=Q(product_model_revision__isnull=False), name="catalog_review_product_model_uniq"),
            models.UniqueConstraint(fields=("product_variant_revision",), condition=Q(product_variant_revision__isnull=False), name="catalog_review_product_variant_uniq"),
            models.UniqueConstraint(fields=("attribute_definition_revision",), condition=Q(attribute_definition_revision__isnull=False), name="catalog_review_attribute_definition_uniq"),
            models.UniqueConstraint(fields=("attribute_choice_revision",), condition=Q(attribute_choice_revision__isnull=False), name="catalog_review_attribute_choice_uniq"),
            models.UniqueConstraint(fields=("brand_revision",), condition=Q(brand_revision__isnull=False), name="catalog_review_brand_uniq"),
            models.UniqueConstraint(fields=("variant_package_revision",), condition=Q(variant_package_revision__isnull=False), name="catalog_review_variant_package_uniq"),
            models.UniqueConstraint(fields=("product_relationship_revision",), condition=Q(product_relationship_revision__isnull=False), name="catalog_review_relationship_uniq"),
            models.UniqueConstraint(fields=("product_identity",), condition=Q(product_identity__isnull=False, status__in=["SUBMITTED", "IN_REVIEW", "APPROVED"]), name="catalog_review_active_product_lifecycle_uniq"),
            models.UniqueConstraint(fields=("product_model_identity",), condition=Q(product_model_identity__isnull=False, status__in=["SUBMITTED", "IN_REVIEW", "APPROVED"]), name="catalog_review_active_model_lifecycle_uniq"),
            models.UniqueConstraint(fields=("product_variant_identity",), condition=Q(product_variant_identity__isnull=False, status__in=["SUBMITTED", "IN_REVIEW", "APPROVED"]), name="catalog_review_active_variant_lifecycle_uniq"),
            models.CheckConstraint(
                condition=(
                    Q(status__in=["SUBMITTED", "IN_REVIEW"], decided_at__isnull=True, published_at__isnull=True)
                    | Q(status__in=["APPROVED", "REJECTED", "WITHDRAWN", "APPLIED"], decided_at__isnull=False, published_at__isnull=True)
                    | Q(status="PUBLISHED", decided_at__isnull=False, published_at__isnull=False)
                ),
                name="catalog_review_timestamps_consistent",
            ),
        ]
        indexes = [
            models.Index(fields=("status", "submitted_at"), name="catalog_review_queue_idx"),
            models.Index(fields=("submitter", "submitted_at"), name="catalog_review_submitter_idx"),
        ]

    def clean(self):
        super().clean()
        revision_targets = (
            "category_revision", "product_revision", "product_model_revision",
            "product_variant_revision", "attribute_definition_revision",
            "attribute_choice_revision", "brand_revision", "variant_package_revision",
            "product_relationship_revision",
        )
        identity_targets = ("product_identity", "product_model_identity", "product_variant_identity")
        targets = [field for field in (*revision_targets, *identity_targets)
                   if getattr(self, f"{field}_id") is not None]
        if len(targets) != 1:
            raise ValidationError("درخواست بازبینی باید دقیقاً یک هدف هویتی یا نسخه‌ای داشته باشد.")
        target_field = targets[0]
        if target_field in identity_targets:
            if self.action not in (self.Action.RETIRE, self.Action.RECOVER):
                raise ValidationError("هدف هویتی فقط برای RETIRE یا RECOVER مجاز است.")
            identity = getattr(self, target_field)
            expected_status = "ACTIVE" if self.action == self.Action.RETIRE else "RETIRED"
            if identity.lifecycle_status != expected_status:
                raise ValidationError("وضعیت هویت با عملیات درخواستی سازگار نیست.")
            if self.required_approvals != 2:
                raise ValidationError("عملیات چرخه عمر هویت به دو تأیید مستقل نیاز دارد.")
        else:
            if self.action in (self.Action.RETIRE, self.Action.RECOVER):
                raise ValidationError("RETIRE و RECOVER باید هدف هویتی داشته باشند.")
            if getattr(self, target_field).status != "DRAFT":
                raise ValidationError("فقط نسخه پیش‌نویس قابل ارسال برای بازبینی است.")
        if self.required_approvals not in (1, 2):
            raise ValidationError({"required_approvals": "تعداد تأییدهای لازم باید یک یا دو باشد."})
        if self.action in (self.Action.RETIRE, self.Action.MERGE, self.Action.RECOVER) and self.required_approvals != 2:
            raise ValidationError("عملیات حساس به دو تأییدکننده مستقل نیاز دارد.")
        if not (self.reason or "").strip():
            raise ValidationError({"reason": "دلیل ارسال برای بازبینی الزامی است."})

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("درخواست بازبینی فقط از سرویس گردش‌کار قابل تغییر است.")
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("تاریخچه درخواست بازبینی قابل حذف نیست.")


class CatalogReviewDecision(models.Model):
    class Decision(models.TextChoices):
        APPROVE = "APPROVE", "تأیید"
        REJECT = "REJECT", "رد"

    request = models.ForeignKey(CatalogReviewRequest, on_delete=models.PROTECT, related_name="decisions")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="catalog_review_decisions")
    decision = models.CharField(max_length=8, choices=Decision.choices)
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(fields=("request", "reviewer"), name="catalog_review_one_decision_per_actor"),
            models.CheckConstraint(condition=Q(decision__in=["APPROVE", "REJECT"]), name="catalog_review_decision_valid"),
        ]
        indexes = [models.Index(fields=("request", "decision"), name="catalog_review_decision_idx")]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("تصمیم بازبین پس از ثبت تغییرناپذیر است.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("تصمیم بازبین قابل حذف نیست.")
