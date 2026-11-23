from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class AttributeValueBase(models.Model):
    attribute_definition_revision = models.ForeignKey(
        "catalog.AttributeDefinitionRevision",
        on_delete=models.PROTECT,
        related_name="%(class)s_values",
    )
    text_value = models.TextField(null=True, blank=True)
    integer_value = models.BigIntegerField(null=True, blank=True)
    decimal_value = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    boolean_value = models.BooleanField(null=True, blank=True)
    date_value = models.DateField(null=True, blank=True)

    class Meta:
        abstract = True

    def clean(self):
        super().clean()
        if not self.attribute_definition_revision_id:
            return
        revision = self.attribute_definition_revision
        definition = revision.attribute_definition
        expected_scope = self.scope
        if definition.scope != expected_scope:
            raise ValidationError({"attribute_definition_revision": "دامنه تعریف ویژگی با محل ذخیره مقدار سازگار نیست."})
        if revision.status != "PUBLISHED":
            raise ValidationError({"attribute_definition_revision": "مقدار فقط به نسخه منتشرشده تعریف ویژگی متصل می‌شود."})

        payload = {
            "TEXT": self.text_value,
            "INTEGER": self.integer_value,
            "DECIMAL": self.decimal_value,
            "BOOLEAN": self.boolean_value,
            "DATE": self.date_value,
        }
        choice_type = definition.data_type in ("SINGLE_CHOICE", "MULTIPLE_CHOICE")
        if choice_type:
            if any(value is not None for value in payload.values()):
                raise ValidationError("ویژگی انتخابی نباید payload مقداری داشته باشد؛ گزینه‌ها جداگانه ثبت می‌شوند.")
        else:
            populated = [key for key, value in payload.items() if value is not None]
            if populated != [definition.data_type]:
                raise ValidationError("دقیقاً یک payload متناسب با نوع ویژگی باید مقدار داشته باشد.")

        value = payload.get(definition.data_type)
        if definition.data_type == "TEXT":
            if revision.text_min_length is not None and len(value) < revision.text_min_length:
                raise ValidationError({"text_value": "متن کوتاه‌تر از حداقل طول مجاز است."})
            if revision.text_max_length is not None and len(value) > revision.text_max_length:
                raise ValidationError({"text_value": "متن بلندتر از حداکثر طول مجاز است."})
            if revision.text_pattern:
                import re
                if re.fullmatch(revision.text_pattern, value) is None:
                    raise ValidationError({"text_value": "متن با الگوی تعریف‌شده مطابقت ندارد."})
        elif definition.data_type == "INTEGER":
            if revision.integer_min is not None and value < revision.integer_min:
                raise ValidationError({"integer_value": "مقدار کمتر از حداقل مجاز است."})
            if revision.integer_max is not None and value > revision.integer_max:
                raise ValidationError({"integer_value": "مقدار بیشتر از حداکثر مجاز است."})
        elif definition.data_type == "DECIMAL":
            if revision.decimal_min is not None and value < revision.decimal_min:
                raise ValidationError({"decimal_value": "مقدار کمتر از حداقل مجاز است."})
            if revision.decimal_max is not None and value > revision.decimal_max:
                raise ValidationError({"decimal_value": "مقدار بیشتر از حداکثر مجاز است."})
        elif definition.data_type == "DATE":
            if revision.date_min is not None and value < revision.date_min:
                raise ValidationError({"date_value": "تاریخ کمتر از حداقل مجاز است."})
            if revision.date_max is not None and value > revision.date_max:
                raise ValidationError({"date_value": "تاریخ بیشتر از حداکثر مجاز است."})

    def save(self, *args, **kwargs):
        if self.pk:
            old = type(self).objects.filter(pk=self.pk).values(
                self.owner_field, "attribute_definition_revision_id"
            ).first()
            if old and (
                old[self.owner_field] != getattr(self, self.owner_field)
                or old["attribute_definition_revision_id"] != self.attribute_definition_revision_id
            ):
                raise ValidationError("مالک و نسخه تعریف ویژگی پس از ایجاد مقدار قابل تغییر نیستند.")
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        owner = getattr(self, self.owner_relation)
        if owner.status == "PUBLISHED":
            raise ValidationError("مقادیر نسخه منتشرشده قابل حذف نیستند.")
        return super().delete(*args, **kwargs)


class ProductAttributeValue(AttributeValueBase):
    product_revision = models.ForeignKey(
        "catalog.ProductRevision", on_delete=models.PROTECT, related_name="attribute_values"
    )
    scope = "PRODUCT"
    owner_field = "product_revision_id"
    owner_relation = "product_revision"

    class Meta:
        ordering = ("product_revision_id", "attribute_definition_revision_id")
        constraints = [models.UniqueConstraint(
            fields=("product_revision", "attribute_definition_revision"),
            name="catalog_product_attr_value_uniq",
        )]


class ProductModelAttributeValue(AttributeValueBase):
    product_model_revision = models.ForeignKey(
        "catalog.ProductModelRevision", on_delete=models.PROTECT, related_name="attribute_values"
    )
    scope = "MODEL"
    owner_field = "product_model_revision_id"
    owner_relation = "product_model_revision"

    class Meta:
        ordering = ("product_model_revision_id", "attribute_definition_revision_id")
        constraints = [models.UniqueConstraint(
            fields=("product_model_revision", "attribute_definition_revision"),
            name="catalog_model_attr_value_uniq",
        )]


class ProductVariantAttributeValue(AttributeValueBase):
    product_variant_revision = models.ForeignKey(
        "catalog.ProductVariantRevision", on_delete=models.PROTECT, related_name="attribute_values"
    )
    scope = "VARIANT"
    owner_field = "product_variant_revision_id"
    owner_relation = "product_variant_revision"

    class Meta:
        ordering = ("product_variant_revision_id", "attribute_definition_revision_id")
        constraints = [models.UniqueConstraint(
            fields=("product_variant_revision", "attribute_definition_revision"),
            name="catalog_variant_attr_value_uniq",
        )]


class AttributeValueChoice(models.Model):
    product_value = models.ForeignKey(
        ProductAttributeValue, null=True, blank=True, on_delete=models.PROTECT,
        related_name="selected_choices",
    )
    product_model_value = models.ForeignKey(
        ProductModelAttributeValue, null=True, blank=True, on_delete=models.PROTECT,
        related_name="selected_choices",
    )
    product_variant_value = models.ForeignKey(
        ProductVariantAttributeValue, null=True, blank=True, on_delete=models.PROTECT,
        related_name="selected_choices",
    )
    choice_revision = models.ForeignKey(
        "catalog.AttributeChoiceRevision", on_delete=models.PROTECT,
        related_name="attribute_value_selections",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(product_value__isnull=False, product_model_value__isnull=True, product_variant_value__isnull=True)
                    | Q(product_value__isnull=True, product_model_value__isnull=False, product_variant_value__isnull=True)
                    | Q(product_value__isnull=True, product_model_value__isnull=True, product_variant_value__isnull=False)
                ),
                name="catalog_attr_choice_exactly_one_owner",
            ),
            models.UniqueConstraint(
                fields=("product_value", "choice_revision"),
                condition=Q(product_value__isnull=False),
                name="catalog_product_value_choice_uniq",
            ),
            models.UniqueConstraint(
                fields=("product_model_value", "choice_revision"),
                condition=Q(product_model_value__isnull=False),
                name="catalog_model_value_choice_uniq",
            ),
            models.UniqueConstraint(
                fields=("product_variant_value", "choice_revision"),
                condition=Q(product_variant_value__isnull=False),
                name="catalog_variant_value_choice_uniq",
            ),
        ]

    def clean(self):
        super().clean()
        owners = [self.product_value_id, self.product_model_value_id, self.product_variant_value_id]
        if sum(value is not None for value in owners) != 1:
            raise ValidationError("هر انتخاب باید دقیقاً به یک مقدار ویژگی متصل باشد.")
        owner = self.product_value or self.product_model_value or self.product_variant_value
        definition_revision = owner.attribute_definition_revision
        definition = definition_revision.attribute_definition
        choice = self.choice_revision
        if definition.data_type not in ("SINGLE_CHOICE", "MULTIPLE_CHOICE"):
            raise ValidationError("این تعریف ویژگی از نوع انتخابی نیست.")
        if choice.status != "PUBLISHED" or not choice.is_active:
            raise ValidationError("فقط نسخه منتشرشده و فعال گزینه قابل انتخاب است.")
        if choice.attribute_choice.attribute_definition_id != definition.pk:
            raise ValidationError("گزینه انتخاب‌شده متعلق به تعریف ویژگی دیگری است.")
        if owner.attribute_definition_revision_id != definition_revision.pk:
            raise ValidationError("نسخه تعریف ویژگی با انتخاب سازگار نیست.")
