from django.conf import settings
from django.db import models
from django.core.exceptions import ValidationError


class SaleUnit(models.Model):
    measurement_unit = models.OneToOneField(
        "measurement.MeasurementUnit",
        on_delete=models.PROTECT,
        related_name="catalog_sale_unit",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("measurement_unit__dimension__code", "measurement_unit__code")
        verbose_name = "واحد فروش"
        verbose_name_plural = "واحدهای فروش"

    def save(self, *args, **kwargs):
        if self.pk:
            original = type(self).objects.filter(pk=self.pk).values_list(
                "measurement_unit_id", flat=True
            ).first()
            if original is not None and original != self.measurement_unit_id:
                raise ValidationError(
                    "هویت واحد اندازه‌گیریِ واحد فروش پس از ایجاد تغییرناپذیر است."
                )
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.measurement_unit.code


class CatalogIdentityLifecycleStatus(models.TextChoices):
    ACTIVE = "ACTIVE", "فعال"
    RETIRED = "RETIRED", "بازنشسته"


class CatalogIdentityLifecycleMixin(models.Model):
    lifecycle_status = models.CharField(
        max_length=8,
        choices=CatalogIdentityLifecycleStatus.choices,
        default=CatalogIdentityLifecycleStatus.ACTIVE,
    )
    lifecycle_changed_at = models.DateTimeField(null=True, blank=True)
    lifecycle_changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        abstract = True


class Product(CatalogIdentityLifecycleMixin, models.Model):
    category = models.ForeignKey(
        "catalog.Category", on_delete=models.PROTECT, related_name="products"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_catalog_products",
    )
    current_published_revision = models.ForeignKey(
        "catalog.ProductRevision",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        ordering = ("id",)
        constraints = [
            models.CheckConstraint(condition=~models.Q(category__isnull=True), name="catalog_product_category_required"),
            models.CheckConstraint(condition=models.Q(lifecycle_status__in=["ACTIVE", "RETIRED"]), name="product_lifecycle_status_valid"),
            models.CheckConstraint(condition=models.Q(lifecycle_status="ACTIVE") | models.Q(lifecycle_changed_at__isnull=False), name="product_retired_requires_timestamp"),
        ]
        verbose_name = "هویت محصول"
        verbose_name_plural = "هویت محصولات"

    def save(self, *args, **kwargs):
        if self.pk:
            original = type(self).objects.filter(pk=self.pk).values("category_id").first()
            if original is not None and original["category_id"] != self.category_id:
                raise ValidationError("تغییر دسته محصول فقط از مسیر مستقل انتقال دسته‌بندی مجاز است.")
        super().save(*args, **kwargs)

    def __str__(self):
        revision = self.current_published_revision
        return revision.name if revision else f"Product #{self.pk}"


class ProductModel(CatalogIdentityLifecycleMixin, models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="models",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_catalog_product_models",
    )
    current_published_revision = models.ForeignKey(
        "catalog.ProductModelRevision",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        ordering = ("product_id", "id")
        constraints = [
            models.CheckConstraint(condition=models.Q(lifecycle_status__in=["ACTIVE", "RETIRED"]), name="productmodel_lifecycle_status_valid"),
            models.CheckConstraint(condition=models.Q(lifecycle_status="ACTIVE") | models.Q(lifecycle_changed_at__isnull=False), name="productmodel_retired_requires_timestamp"),
        ]
        verbose_name = "هویت مدل محصول"
        verbose_name_plural = "هویت مدل‌های محصول"

    def __str__(self):
        revision = self.current_published_revision
        return revision.name if revision else f"ProductModel #{self.pk}"


class ProductVariant(CatalogIdentityLifecycleMixin, models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="variants",
    )
    sale_unit = models.ForeignKey(
        "catalog.SaleUnit",
        on_delete=models.PROTECT,
        related_name="catalog_variants",
    )
    product_model = models.ForeignKey(
        ProductModel,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="variants",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_catalog_product_variants",
    )
    current_published_revision = models.ForeignKey(
        "catalog.ProductVariantRevision",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        ordering = ("product_id", "id")
        constraints = [
            models.CheckConstraint(condition=models.Q(lifecycle_status__in=["ACTIVE", "RETIRED"]), name="productvariant_lifecycle_status_valid"),
            models.CheckConstraint(condition=models.Q(lifecycle_status="ACTIVE") | models.Q(lifecycle_changed_at__isnull=False), name="productvariant_retired_requires_timestamp"),
        ]
        verbose_name = "هویت گونه محصول"
        verbose_name_plural = "هویت گونه‌های محصول"

    def __str__(self):
        revision = self.current_published_revision
        return revision.name if revision and revision.name else f"ProductVariant #{self.pk}"


class Category(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_catalog_categories",
    )
    current_published_revision = models.ForeignKey(
        "catalog.CategoryRevision",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        ordering = ("id",)
        verbose_name = "هویت دسته‌بندی"
        verbose_name_plural = "هویت دسته‌بندی‌ها"

    def __str__(self):
        revision = self.current_published_revision
        return revision.name if revision else f"Category #{self.pk}"



class AttributeChoice(models.Model):
    attribute_definition = models.ForeignKey(
        "catalog.AttributeDefinition", on_delete=models.PROTECT, related_name="choices"
    )
    code = models.SlugField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="created_catalog_attribute_choices"
    )
    current_published_revision = models.ForeignKey(
        "catalog.AttributeChoiceRevision", null=True, blank=True,
        on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ("attribute_definition_id", "code")
        constraints = [
            models.UniqueConstraint(
                fields=("attribute_definition", "code"),
                name="catalog_attribute_choice_code_uniq",
            )
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            original = type(self).objects.filter(pk=self.pk).values(
                "attribute_definition_id", "code"
            ).first()
            if original and (
                original["attribute_definition_id"] != self.attribute_definition_id
                or original["code"] != self.code
            ):
                raise ValidationError("هویت ویژگی و کد گزینه پس از ایجاد قابل تغییر نیست.")
        super().save(*args, **kwargs)


class AttributeDefinition(models.Model):
    class Scope(models.TextChoices):
        PRODUCT = "PRODUCT", "محصول"
        MODEL = "MODEL", "مدل"
        VARIANT = "VARIANT", "گونه"

    class DataType(models.TextChoices):
        TEXT = "TEXT", "متن"
        INTEGER = "INTEGER", "عدد صحیح"
        DECIMAL = "DECIMAL", "عدد اعشاری"
        BOOLEAN = "BOOLEAN", "درست/نادرست"
        DATE = "DATE", "تاریخ"
        SINGLE_CHOICE = "SINGLE_CHOICE", "انتخاب تکی"
        MULTIPLE_CHOICE = "MULTIPLE_CHOICE", "انتخاب چندگانه"

    code = models.SlugField(max_length=80, unique=True)
    scope = models.CharField(max_length=12, choices=Scope.choices)
    data_type = models.CharField(max_length=20, choices=DataType.choices)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_catalog_attribute_definitions",
    )
    current_published_revision = models.ForeignKey(
        "catalog.AttributeDefinitionRevision",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        ordering = ("code",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(scope__in=["PRODUCT", "MODEL", "VARIANT"]),
                name="catalog_attribute_scope_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(data_type__in=[
                    "TEXT", "INTEGER", "DECIMAL", "BOOLEAN", "DATE", "SINGLE_CHOICE", "MULTIPLE_CHOICE"
                ]),
                name="catalog_attribute_data_type_valid",
            ),
        ]
        verbose_name = "تعریف ویژگی"
        verbose_name_plural = "تعریف ویژگی‌ها"

    def save(self, *args, **kwargs):
        if self.pk:
            original = type(self).objects.filter(pk=self.pk).values("code", "scope", "data_type").first()
            if original and (
                original["code"] != self.code
                or original["scope"] != self.scope
                or original["data_type"] != self.data_type
            ):
                from django.core.exceptions import ValidationError
                raise ValidationError("کد، دامنه و نوع داده ویژگی پس از ایجاد هویت قابل تغییر نیست.")
        super().save(*args, **kwargs)

    def __str__(self):
        revision = self.current_published_revision
        return revision.label if revision else self.code


class Brand(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="created_catalog_brands",
    )
    current_published_revision = models.ForeignKey(
        "catalog.BrandRevision", null=True, blank=True, on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        ordering = ("id",)
        verbose_name = "هویت برند"
        verbose_name_plural = "هویت برندها"

    def __str__(self):
        revision = self.current_published_revision
        return revision.canonical_name if revision else f"Brand #{self.pk}"


class BrandAlias(models.Model):
    class Namespace(models.TextChoices):
        GLOBAL = "GLOBAL", "عمومی"
        MANUFACTURER = "MANUFACTURER", "سازنده"
        LOCAL = "LOCAL", "محلی"

    brand = models.ForeignKey(Brand, on_delete=models.PROTECT, related_name="aliases")
    namespace = models.CharField(max_length=32, default=Namespace.GLOBAL)
    alias = models.CharField(max_length=200)
    normalized_alias = models.CharField(max_length=200, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="created_catalog_brand_aliases",
    )

    class Meta:
        ordering = ("namespace", "normalized_alias", "id")
        constraints = [
            models.UniqueConstraint(
                fields=("namespace", "normalized_alias"),
                name="catalog_brand_alias_namespace_value_uniq",
            ),
        ]
        verbose_name = "نام مستعار برند"
        verbose_name_plural = "نام‌های مستعار برند"

    def clean(self):
        super().clean()
        from unicodedata import normalize
        value = " ".join(normalize("NFKC", self.alias or "").casefold().split())
        if not value:
            raise ValidationError({"alias": "نام مستعار برند الزامی است."})
        if len(value) > 200:
            raise ValidationError({"alias": "نام مستعار پس از نرمال‌سازی بیش از حد مجاز است."})
        self.normalized_alias = value
        if not self.namespace or self.namespace != self.namespace.strip().upper():
            raise ValidationError({"namespace": "فضای نام باید به‌صورت کد بزرگ و بدون فاصله باشد."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class PackageType(models.Model):
    code = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="created_catalog_package_types",
    )

    class Meta:
        ordering = ("code",)
        verbose_name = "نوع بسته‌بندی"
        verbose_name_plural = "انواع بسته‌بندی"

    def clean(self):
        super().clean()
        self.code = (self.code or "").strip().lower()
        self.name = (self.name or "").strip()
        if not self.code:
            raise ValidationError({"code": "کد نوع بسته‌بندی الزامی است."})
        if not self.name:
            raise ValidationError({"name": "عنوان نوع بسته‌بندی الزامی است."})

    def save(self, *args, **kwargs):
        if self.pk:
            old_code = type(self).objects.filter(pk=self.pk).values_list("code", flat=True).first()
            if old_code is not None and old_code != self.code:
                raise ValidationError("کد هویتی نوع بسته‌بندی پس از ایجاد قابل تغییر نیست.")
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class VariantPackage(models.Model):
    product_variant = models.ForeignKey(
        ProductVariant, on_delete=models.PROTECT, related_name="packages"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="created_catalog_variant_packages",
    )
    current_published_revision = models.ForeignKey(
        "catalog.VariantPackageRevision", null=True, blank=True,
        on_delete=models.PROTECT, related_name="+",
    )

    class Meta:
        ordering = ("product_variant_id", "id")
        verbose_name = "هویت بسته گونه محصول"
        verbose_name_plural = "هویت بسته‌های گونه محصول"

    def save(self, *args, **kwargs):
        if self.pk:
            original_variant_id = type(self).objects.filter(pk=self.pk).values_list(
                "product_variant_id", flat=True
            ).first()
            if original_variant_id is not None and original_variant_id != self.product_variant_id:
                raise ValidationError("هویت گونه والد بسته پس از ایجاد قابل تغییر نیست.")
        return super().save(*args, **kwargs)

    def __str__(self):
        revision = self.current_published_revision
        return revision.name if revision else f"VariantPackage #{self.pk}"
