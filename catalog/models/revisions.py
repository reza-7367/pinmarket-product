import re
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


class RevisionStatus(models.TextChoices):
    DRAFT = "DRAFT", "پیش‌نویس"
    PUBLISHED = "PUBLISHED", "منتشرشده"


class MeasurementRevisionPinSource(models.TextChoices):
    EXPLICIT = "EXPLICIT", "ارجاع دقیق"
    BACKFILLED_CURRENT_STATE = "BACKFILLED_CURRENT_STATE", "بازسازی‌شده از وضعیت جاری هنگام مهاجرت"



class ImmutablePublishedRevisionMixin(models.Model):
    revision_number = models.PositiveIntegerField()
    status = models.CharField(
        max_length=12,
        choices=RevisionStatus.choices,
        default=RevisionStatus.DRAFT,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.pk:
            old_status = type(self).objects.filter(pk=self.pk).values_list("status", flat=True).first()
            if old_status == RevisionStatus.PUBLISHED:
                raise ValidationError("نسخه منتشرشده قابل ویرایش نیست؛ نسخه جدید ایجاد کنید.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.status == RevisionStatus.PUBLISHED:
            raise ValidationError("نسخه منتشرشده قابل حذف نیست.")
        return super().delete(*args, **kwargs)


class CategoryRevision(ImmutablePublishedRevisionMixin):
    category = models.ForeignKey(
        "catalog.Category",
        on_delete=models.PROTECT,
        related_name="revisions",
    )
    parent_revision = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="child_revisions",
    )
    name = models.CharField(max_length=250)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ("category_id", "revision_number")
        constraints = [
            models.UniqueConstraint(fields=("category", "revision_number"), name="catalog_category_revision_number_uniq"),
            models.CheckConstraint(condition=Q(revision_number__gt=0), name="catalog_category_revision_number_positive"),
            models.CheckConstraint(
                condition=Q(status="DRAFT", published_at__isnull=True)
                | Q(status="PUBLISHED", published_at__isnull=False),
                name="catalog_category_revision_publish_timestamp",
            ),
        ]
        verbose_name = "نسخه دسته‌بندی"
        verbose_name_plural = "نسخه‌های دسته‌بندی"

    def clean(self):
        super().clean()
        if self.pk:
            old_category_id = type(self).objects.filter(pk=self.pk).values_list(
                "category_id", flat=True
            ).first()
            if old_category_id is not None and old_category_id != self.category_id:
                raise ValidationError({"category": "مالک هویتی نسخه دسته‌بندی تغییرناپذیر است."})
        if not self.parent_revision_id:
            return
        if self.pk and self.parent_revision_id == self.pk:
            raise ValidationError("یک دسته‌بندی نمی‌تواند والد نسخه خودش باشد.")
        parent = self.parent_revision
        if self.category_id and parent.category_id == self.category_id:
            raise ValidationError("یک دسته‌بندی نمی‌تواند والد مستقیم خودش باشد.")
        seen = {self.category_id}
        cursor = parent
        while cursor is not None:
            if cursor.category_id in seen:
                raise ValidationError("ساختار دسته‌بندی نمی‌تواند چرخه داشته باشد.")
            seen.add(cursor.category_id)
            cursor = cursor.parent_revision

    def save(self, *args, **kwargs):
        if self.pk:
            old_category_id = type(self).objects.filter(pk=self.pk).values_list(
                "category_id", flat=True
            ).first()
            if old_category_id is not None and old_category_id != self.category_id:
                raise ValidationError({"category": "مالک هویتی نسخه دسته‌بندی تغییرناپذیر است."})
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} · r{self.revision_number}"


class ProductRevision(ImmutablePublishedRevisionMixin):
    product = models.ForeignKey(
        "catalog.Product",
        on_delete=models.PROTECT,
        related_name="revisions",
    )
    category_revision = models.ForeignKey(
        "catalog.CategoryRevision",
        on_delete=models.PROTECT,
        related_name="product_revisions",
    )
    brand_revision = models.ForeignKey(
        "catalog.BrandRevision",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="product_revisions",
    )
    name = models.CharField(max_length=250)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ("product_id", "revision_number")
        constraints = [
            models.UniqueConstraint(
                fields=("product", "revision_number"),
                name="catalog_product_revision_number_uniq",
            ),
            models.CheckConstraint(
                condition=Q(revision_number__gt=0),
                name="catalog_product_revision_number_positive",
            ),
            models.CheckConstraint(
                condition=Q(status="DRAFT", published_at__isnull=True)
                | Q(status="PUBLISHED", published_at__isnull=False),
                name="catalog_product_revision_publish_timestamp",
            ),
        ]
        verbose_name = "نسخه محصول"
        verbose_name_plural = "نسخه‌های محصول"

    def clean(self):
        super().clean()
        if self.product_id and self.category_revision_id:
            if self.product.category_id != self.category_revision.category_id:
                raise ValidationError("دسته نسخه محصول باید با دسته مرجع هویت محصول یکسان باشد.")

    def __str__(self):
        return f"{self.name} · r{self.revision_number}"


class ProductModelRevision(ImmutablePublishedRevisionMixin):
    product_model = models.ForeignKey(
        "catalog.ProductModel",
        on_delete=models.PROTECT,
        related_name="revisions",
    )
    product_revision = models.ForeignKey(
        ProductRevision,
        on_delete=models.PROTECT,
        related_name="model_revisions",
    )
    name = models.CharField(max_length=250)
    model_code = models.CharField(max_length=120, blank=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ("product_model_id", "revision_number")
        constraints = [
            models.UniqueConstraint(
                fields=("product_model", "revision_number"),
                name="catalog_model_revision_number_uniq",
            ),
            models.CheckConstraint(
                condition=Q(revision_number__gt=0),
                name="catalog_model_revision_number_positive",
            ),
            models.CheckConstraint(
                condition=Q(status="DRAFT", published_at__isnull=True)
                | Q(status="PUBLISHED", published_at__isnull=False),
                name="catalog_model_revision_publish_timestamp",
            ),
        ]
        verbose_name = "نسخه مدل محصول"
        verbose_name_plural = "نسخه‌های مدل محصول"

    def clean(self):
        super().clean()
        if self.product_model_id and self.product_revision_id:
            model_product_id = self.product_model.product_id
            revision_product_id = self.product_revision.product_id
            if model_product_id != revision_product_id:
                raise ValidationError("نسخه مدل باید به نسخه‌ای از همان محصول والد متصل باشد.")

    def __str__(self):
        return f"{self.name} · r{self.revision_number}"


class ProductVariantRevision(ImmutablePublishedRevisionMixin):
    product_variant = models.ForeignKey(
        "catalog.ProductVariant",
        on_delete=models.PROTECT,
        related_name="revisions",
    )
    product_revision = models.ForeignKey(
        ProductRevision,
        on_delete=models.PROTECT,
        related_name="variant_revisions",
    )
    product_model_revision = models.ForeignKey(
        ProductModelRevision,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="variant_revisions",
    )
    sale_unit = models.ForeignKey(
        "measurement.SaleUnit",
        on_delete=models.PROTECT,
        related_name="catalog_variant_revisions",
    )
    sale_unit_revision = models.ForeignKey(
        "measurement.MeasurementUnitRevision",
        on_delete=models.PROTECT,
        related_name="catalog_variant_revisions",
    )
    sale_unit_revision_source = models.CharField(
        max_length=32,
        choices=MeasurementRevisionPinSource.choices,
        default=MeasurementRevisionPinSource.EXPLICIT,
    )
    name = models.CharField(max_length=250, blank=True)
    minimum_quantity = models.DecimalField(max_digits=18, decimal_places=6)
    maximum_quantity = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    sale_increment = models.DecimalField(max_digits=18, decimal_places=6)

    class Meta:
        ordering = ("product_variant_id", "revision_number")
        constraints = [
            models.UniqueConstraint(
                fields=("product_variant", "revision_number"),
                name="catalog_variant_revision_number_uniq",
            ),
            models.CheckConstraint(
                condition=Q(revision_number__gt=0),
                name="catalog_variant_revision_number_positive",
            ),
            models.CheckConstraint(
                condition=Q(status="DRAFT", published_at__isnull=True)
                | Q(status="PUBLISHED", published_at__isnull=False),
                name="catalog_variant_revision_publish_timestamp",
            ),
            models.CheckConstraint(
                condition=Q(minimum_quantity__gt=0),
                name="catalog_variant_min_quantity_positive",
            ),
            models.CheckConstraint(
                condition=Q(sale_increment__gt=0),
                name="catalog_variant_increment_positive",
            ),
            models.CheckConstraint(
                condition=Q(maximum_quantity__isnull=True)
                | Q(maximum_quantity__gte=F("minimum_quantity")),
                name="catalog_variant_max_gte_min",
            ),
            models.CheckConstraint(
                condition=Q(sale_unit_revision_source__in=["EXPLICIT", "BACKFILLED_CURRENT_STATE"]),
                name="catalog_variant_measurement_pin_source_valid",
            ),
        ]
        verbose_name = "نسخه گونه محصول"
        verbose_name_plural = "نسخه‌های گونه محصول"

    def save(self, *args, **kwargs):
        if not self.sale_unit_revision_id and self.sale_unit_id:
            measurement_unit = self.sale_unit.measurement_unit
            self.sale_unit_revision_id = measurement_unit.current_published_revision_id
            self.sale_unit_revision_source = MeasurementRevisionPinSource.EXPLICIT
        return super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if not self.product_variant_id:
            return
        variant = self.product_variant
        if self.sale_unit_id and variant.sale_unit_id != self.sale_unit_id:
            raise ValidationError("واحد فروش گونه پس از ایجاد هویت قابل تغییر نیست؛ برای مبنای فروش جدید گونه تازه بسازید.")
        if self.sale_unit_id and self.sale_unit_revision_id:
            sale_unit = self.sale_unit
            measurement_revision = self.sale_unit_revision
            if measurement_revision.measurement_unit_id != sale_unit.measurement_unit_id:
                raise ValidationError("نسخه دقیق واحد اندازه‌گیری باید متعلق به واحد فروش همین گونه باشد.")
            if measurement_revision.status != "PUBLISHED":
                raise ValidationError("نسخه دقیق واحد اندازه‌گیری باید منتشرشده باشد.")
        if self.product_revision_id and variant.product_id != self.product_revision.product_id:
            raise ValidationError("نسخه گونه باید به نسخه‌ای از همان محصول والد متصل باشد.")
        if variant.product_model_id:
            if not self.product_model_revision_id:
                raise ValidationError("گونه وابسته به مدل باید نسخه دقیق همان مدل را ارجاع دهد.")
            if self.product_model_revision.product_model_id != variant.product_model_id:
                raise ValidationError("نسخه مدل انتخاب‌شده متعلق به مدل این گونه نیست.")
            if self.product_model_revision.product_revision_id != self.product_revision_id:
                raise ValidationError("نسخه مدل و گونه باید به همان نسخه محصول والد متصل باشند.")
        elif self.product_model_revision_id:
            raise ValidationError("گونه مستقل از مدل نباید نسخه مدل داشته باشد.")

    def __str__(self):
        label = self.name or f"Variant #{self.product_variant_id}"
        return f"{label} · r{self.revision_number}"



class AttributeDefinitionRevision(ImmutablePublishedRevisionMixin):
    attribute_definition = models.ForeignKey(
        "catalog.AttributeDefinition",
        on_delete=models.PROTECT,
        related_name="revisions",
    )
    label = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    help_text = models.TextField(blank=True)
    unit = models.ForeignKey(
        "measurement.MeasurementUnit",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="catalog_attribute_revisions",
    )
    unit_revision = models.ForeignKey(
        "measurement.MeasurementUnitRevision",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="catalog_attribute_definition_revisions",
    )
    unit_revision_source = models.CharField(
        max_length=32,
        choices=MeasurementRevisionPinSource.choices,
        null=True,
        blank=True,
    )
    text_min_length = models.PositiveIntegerField(null=True, blank=True)
    text_max_length = models.PositiveIntegerField(null=True, blank=True)
    text_pattern = models.CharField(max_length=500, blank=True)
    integer_min = models.BigIntegerField(null=True, blank=True)
    integer_max = models.BigIntegerField(null=True, blank=True)
    decimal_min = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    decimal_max = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    date_min = models.DateField(null=True, blank=True)
    date_max = models.DateField(null=True, blank=True)
    max_choices = models.PositiveIntegerField(null=True, blank=True)
    is_filterable = models.BooleanField(default=False)
    is_searchable = models.BooleanField(default=False)
    display_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("attribute_definition_id", "revision_number")
        constraints = [
            models.UniqueConstraint(
                fields=("attribute_definition", "revision_number"),
                name="catalog_attribute_revision_number_uniq",
            ),
            models.CheckConstraint(
                condition=Q(revision_number__gt=0),
                name="catalog_attribute_revision_number_positive",
            ),
            models.CheckConstraint(
                condition=Q(status="DRAFT", published_at__isnull=True)
                | Q(status="PUBLISHED", published_at__isnull=False),
                name="catalog_attribute_revision_publish_timestamp",
            ),
            models.CheckConstraint(
                condition=Q(text_max_length__isnull=True)
                | Q(text_min_length__isnull=True)
                | Q(text_max_length__gte=F("text_min_length")),
                name="catalog_attribute_text_length_range",
            ),
            models.CheckConstraint(
                condition=Q(integer_max__isnull=True)
                | Q(integer_min__isnull=True)
                | Q(integer_max__gte=F("integer_min")),
                name="catalog_attribute_integer_range",
            ),
            models.CheckConstraint(
                condition=Q(decimal_max__isnull=True)
                | Q(decimal_min__isnull=True)
                | Q(decimal_max__gte=F("decimal_min")),
                name="catalog_attribute_decimal_range",
            ),
            models.CheckConstraint(
                condition=Q(date_max__isnull=True)
                | Q(date_min__isnull=True)
                | Q(date_max__gte=F("date_min")),
                name="catalog_attribute_date_range",
            ),
            models.CheckConstraint(
                condition=Q(max_choices__isnull=True) | Q(max_choices__gt=0),
                name="catalog_attribute_max_choices_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(unit__isnull=True, unit_revision__isnull=True, unit_revision_source__isnull=True)
                    | Q(
                        unit__isnull=False,
                        unit_revision__isnull=False,
                        unit_revision_source__isnull=False,
                        unit_revision_source__in=["EXPLICIT", "BACKFILLED_CURRENT_STATE"],
                    )
                ),
                name="catalog_attribute_measurement_pin_pair_valid",
            ),
        ]
        verbose_name = "نسخه تعریف ویژگی"
        verbose_name_plural = "نسخه‌های تعریف ویژگی"

    def save(self, *args, **kwargs):
        if self.unit_id and not self.unit_revision_id:
            self.unit_revision_id = self.unit.current_published_revision_id
            self.unit_revision_source = MeasurementRevisionPinSource.EXPLICIT
        elif not self.unit_id:
            self.unit_revision_id = None
            self.unit_revision_source = None
        return super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if not self.attribute_definition_id:
            return
        data_type = self.attribute_definition.data_type
        if self.text_pattern:
            try:
                re.compile(self.text_pattern)
            except re.error as exc:
                raise ValidationError({"text_pattern": "الگوی عبارت منظم معتبر نیست."}) from exc
        text_fields = (self.text_min_length, self.text_max_length, self.text_pattern)
        integer_fields = (self.integer_min, self.integer_max)
        decimal_fields = (self.decimal_min, self.decimal_max)
        date_fields = (self.date_min, self.date_max)
        if data_type != "TEXT" and any(value not in (None, "") for value in text_fields):
            raise ValidationError("قواعد طول و الگوی متن فقط برای ویژگی TEXT مجاز است.")
        if data_type != "INTEGER" and any(value is not None for value in integer_fields):
            raise ValidationError("محدوده صحیح فقط برای ویژگی INTEGER مجاز است.")
        if data_type != "DECIMAL" and any(value is not None for value in decimal_fields):
            raise ValidationError("محدوده اعشاری فقط برای ویژگی DECIMAL مجاز است.")
        if data_type != "DATE" and any(value is not None for value in date_fields):
            raise ValidationError("محدوده تاریخ فقط برای ویژگی DATE مجاز است.")
        if data_type != "DECIMAL" and (self.unit_id or self.unit_revision_id):
            raise ValidationError("واحد اندازه‌گیری فقط برای ویژگی DECIMAL مجاز است.")
        if bool(self.unit_id) != bool(self.unit_revision_id):
            raise ValidationError("هویت واحد و نسخه دقیق آن باید هم‌زمان تعیین شوند.")
        if self.unit_id and self.unit_revision_id:
            if self.unit_revision.measurement_unit_id != self.unit_id:
                raise ValidationError("نسخه دقیق انتخاب‌شده متعلق به هویت واحد اندازه‌گیری نیست.")
            if self.unit_revision.status != "PUBLISHED":
                raise ValidationError("نسخه دقیق واحد اندازه‌گیری باید منتشرشده باشد.")
        if bool(self.unit_revision_id) != bool(self.unit_revision_source):
            raise ValidationError("منشأ ارجاع نسخه واحد باید همراه با نسخه دقیق ثبت شود.")
        if data_type == "SINGLE_CHOICE" and self.max_choices not in (None, 1):
            raise ValidationError("ویژگی انتخاب تکی حداکثر یک گزینه دارد.")
        if data_type not in ("SINGLE_CHOICE", "MULTIPLE_CHOICE") and self.max_choices is not None:
            raise ValidationError("حداکثر تعداد انتخاب فقط برای ویژگی‌های انتخابی مجاز است.")

    def __str__(self):
        return f"{self.label} · r{self.revision_number}"


class AttributeChoiceRevision(ImmutablePublishedRevisionMixin):
    attribute_choice = models.ForeignKey(
        "catalog.AttributeChoice", on_delete=models.PROTECT, related_name="revisions"
    )
    label = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("attribute_choice_id", "revision_number")
        constraints = [
            models.UniqueConstraint(
                fields=("attribute_choice", "revision_number"),
                name="catalog_attribute_choice_revision_uniq",
            ),
            models.CheckConstraint(
                condition=Q(revision_number__gt=0),
                name="catalog_attribute_choice_revision_positive",
            ),
            models.CheckConstraint(
                condition=Q(status="DRAFT", published_at__isnull=True)
                | Q(status="PUBLISHED", published_at__isnull=False),
                name="catalog_attribute_choice_revision_timestamp",
            ),
        ]

    def clean(self):
        super().clean()
        if self.attribute_choice_id and self.attribute_choice.attribute_definition.data_type not in (
            "SINGLE_CHOICE", "MULTIPLE_CHOICE"
        ):
            raise ValidationError("گزینه فقط برای ویژگی‌های انتخابی مجاز است.")
        if not self.label.strip():
            raise ValidationError({"label": "عنوان گزینه الزامی است."})


class CategoryAttribute(models.Model):
    category_revision = models.ForeignKey(
        CategoryRevision, on_delete=models.PROTECT, related_name="attribute_configurations"
    )
    attribute_definition = models.ForeignKey(
        "catalog.AttributeDefinition", on_delete=models.PROTECT, related_name="category_configurations"
    )
    attribute_definition_revision = models.ForeignKey(
        "catalog.AttributeDefinitionRevision", on_delete=models.PROTECT,
        related_name="category_configurations"
    )
    class AllowedChoiceMode(models.TextChoices):
        ALL = "ALL", "همه گزینه‌های فعال"
        RESTRICTED = "RESTRICTED", "مجموعه محدود"

    allowed_choice_mode = models.CharField(
        max_length=12, choices=AllowedChoiceMode.choices, default=AllowedChoiceMode.ALL
    )
    is_enabled = models.BooleanField(default=True)
    is_required = models.BooleanField(default=False)
    is_filterable = models.BooleanField(default=False)
    is_searchable = models.BooleanField(default=False)
    display_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("display_order", "attribute_definition_id")
        constraints = [
            models.UniqueConstraint(
                fields=("category_revision", "attribute_definition"),
                name="catalog_category_attribute_uniq",
            ),
            models.CheckConstraint(
                condition=models.Q(is_required=False) | models.Q(is_enabled=True),
                name="catalog_category_attribute_required_enabled",
            ),
        ]
        verbose_name = "ویژگی دسته‌بندی"
        verbose_name_plural = "ویژگی‌های دسته‌بندی"

    def clean(self):
        super().clean()
        if not self.category_revision_id or not self.attribute_definition_id:
            return
        if self.is_required and not self.is_enabled:
            raise ValidationError("ویژگی غیرفعال نمی‌تواند اجباری باشد.")
        if self.category_revision.status != RevisionStatus.DRAFT:
            raise ValidationError("تنظیم ویژگی فقط روی نسخه پیش‌نویس دسته‌بندی مجاز است.")
        if (
            self.attribute_definition_revision_id is None
            or self.attribute_definition_revision.attribute_definition_id != self.attribute_definition_id
            or self.attribute_definition_revision.status != RevisionStatus.PUBLISHED
        ):
            raise ValidationError("نسخه دقیق تعریف ویژگی باید متعلق به همان هویت و منتشرشده باشد.")
        if self.attribute_definition.data_type not in ("SINGLE_CHOICE", "MULTIPLE_CHOICE") and self.allowed_choice_mode != "ALL":
            raise ValidationError("محدودیت گزینه فقط برای ویژگی‌های انتخابی مجاز است.")
        from catalog.services.attributes import validate_category_attribute_inheritance
        validate_category_attribute_inheritance(
            category_revision_id=self.category_revision_id,
            attribute_definition_id=self.attribute_definition_id,
            is_enabled=self.is_enabled,
            is_required=self.is_required,
            allowed_choice_mode=self.allowed_choice_mode,
            allowed_choice_ids=None,
        )

    def __str__(self):
        return f"{self.category_revision} · {self.attribute_definition}"


class CategoryAttributeChoice(models.Model):
    category_attribute = models.ForeignKey(
        CategoryAttribute, on_delete=models.PROTECT, related_name="allowed_choices"
    )
    choice_revision = models.ForeignKey(
        AttributeChoiceRevision, on_delete=models.PROTECT, related_name="category_configurations"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("category_attribute", "choice_revision"),
                name="catalog_category_attribute_choice_uniq",
            )
        ]

    def clean(self):
        super().clean()
        if not self.category_attribute_id or not self.choice_revision_id:
            return
        if self.category_attribute.allowed_choice_mode != "RESTRICTED":
            raise ValidationError("گزینه مشخص فقط در حالت مجموعه محدود مجاز است.")
        revision = self.choice_revision
        if revision.status != RevisionStatus.PUBLISHED or not revision.is_active:
            raise ValidationError("گزینه باید منتشرشده و فعال باشد.")
        if revision.attribute_choice.attribute_definition_id != self.category_attribute.attribute_definition_id:
            raise ValidationError("گزینه متعلق به تعریف ویژگی دیگری است.")
        if self.category_attribute.category_revision.status != RevisionStatus.DRAFT:
            raise ValidationError("تنظیم گزینه فقط روی نسخه پیش‌نویس مجاز است.")



class BrandRevision(ImmutablePublishedRevisionMixin):
    brand = models.ForeignKey(
        "catalog.Brand", on_delete=models.PROTECT, related_name="revisions"
    )
    canonical_name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    website_url = models.URLField(max_length=500, blank=True)

    class Meta:
        ordering = ("brand_id", "revision_number")
        constraints = [
            models.UniqueConstraint(
                fields=("brand", "revision_number"),
                name="catalog_brand_revision_number_uniq",
            ),
            models.CheckConstraint(
                condition=Q(revision_number__gt=0),
                name="catalog_brand_revision_number_positive",
            ),
            models.CheckConstraint(
                condition=Q(status="DRAFT", published_at__isnull=True)
                | Q(status="PUBLISHED", published_at__isnull=False),
                name="catalog_brand_revision_timestamp",
            ),
        ]
        verbose_name = "نسخه برند"
        verbose_name_plural = "نسخه‌های برند"

    def clean(self):
        super().clean()
        self.canonical_name = (self.canonical_name or "").strip()
        if not self.canonical_name:
            raise ValidationError({"canonical_name": "نام رسمی برند الزامی است."})


class VariantPackageRevision(ImmutablePublishedRevisionMixin):
    class PackagingLevel(models.TextChoices):
        CONSUMER_UNIT = "CONSUMER_UNIT", "واحد مصرف‌کننده"
        INNER_PACK = "INNER_PACK", "بسته داخلی"
        CASE = "CASE", "کارتن"
        PALLET = "PALLET", "پالت"

    variant_package = models.ForeignKey(
        "catalog.VariantPackage", on_delete=models.PROTECT, related_name="revisions"
    )
    product_variant_revision = models.ForeignKey(
        ProductVariantRevision, on_delete=models.PROTECT, related_name="package_revisions"
    )
    package_type = models.ForeignKey(
        "catalog.PackageType", on_delete=models.PROTECT, related_name="package_revisions"
    )
    name = models.CharField(max_length=200)
    packaging_level = models.CharField(max_length=20, choices=PackagingLevel.choices)
    quantity = models.DecimalField(max_digits=18, decimal_places=6)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ("variant_package_id", "revision_number")
        constraints = [
            models.UniqueConstraint(fields=("variant_package", "revision_number"), name="catalog_variant_package_revision_uniq"),
            models.CheckConstraint(condition=Q(revision_number__gt=0), name="catalog_variant_package_revision_positive"),
            models.CheckConstraint(
                condition=Q(status="DRAFT", published_at__isnull=True) | Q(status="PUBLISHED", published_at__isnull=False),
                name="catalog_variant_package_revision_timestamp",
            ),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="catalog_variant_package_quantity_positive"),
            models.CheckConstraint(
                condition=Q(packaging_level__in=["CONSUMER_UNIT", "INNER_PACK", "CASE", "PALLET"]),
                name="catalog_variant_package_level_valid",
            ),
        ]
        verbose_name = "نسخه بسته گونه محصول"
        verbose_name_plural = "نسخه‌های بسته گونه محصول"

    def clean(self):
        super().clean()
        self.name = (self.name or "").strip()
        if not self.name:
            raise ValidationError({"name": "نام نمایشی بسته الزامی است."})
        if self.quantity is None or self.quantity <= 0:
            raise ValidationError({"quantity": "مقدار محتویات بسته باید مثبت باشد."})
        if self.variant_package_id and self.product_variant_revision_id:
            if self.variant_package.product_variant_id != self.product_variant_revision.product_variant_id:
                raise ValidationError("نسخه مرجع انتخاب‌شده متعلق به گونه این بسته نیست.")
            if self.product_variant_revision.status != RevisionStatus.PUBLISHED:
                raise ValidationError("بسته باید به نسخه منتشرشده و دقیق گونه محصول متصل شود.")
        if self.package_type_id and not self.package_type.is_active:
            raise ValidationError({"package_type": "نوع بسته‌بندی غیرفعال است."})

    def __str__(self):
        return f"{self.name} · r{self.revision_number}"
