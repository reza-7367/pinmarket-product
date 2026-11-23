from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction

from catalog.models import (
    AttributeChoiceRevision,
    AttributeDefinitionRevision,
    AttributeValueChoice,
    CategoryRevision,
    ProductAttributeValue,
    ProductModelAttributeValue,
    ProductRevision,
    ProductVariantAttributeValue,
)
from catalog.services.attributes import get_effective_category_attributes
from catalog.services.authorization import require_catalog_permission


VALUE_MODELS = {
    "PRODUCT": (ProductAttributeValue, "product_revision", "product_value"),
    "MODEL": (ProductModelAttributeValue, "product_model_revision", "product_model_value"),
    "VARIANT": (ProductVariantAttributeValue, "product_variant_revision", "product_variant_value"),
}


def _lock_attribute_owner_revision_chain(*, scope, owner_revision_id):
    """Lock CategoryRevision -> ProductRevision -> dependent owner revision.

    This matches publication's revision priority and keeps CategoryRevision
    ahead of the final permission Assignment used by attribute-value writes.
    """
    model, owner_field, _ = VALUE_MODELS[scope]
    owner_model = model._meta.get_field(owner_field).remote_field.model
    if scope == "PRODUCT":
        product_revision_id = owner_revision_id
    else:
        product_revision_id = owner_model.objects.values_list(
            "product_revision_id", flat=True
        ).get(pk=owner_revision_id)

    category_revision_id = ProductRevision.objects.values_list(
        "category_revision_id", flat=True
    ).get(pk=product_revision_id)
    CategoryRevision.objects.select_for_update().get(pk=category_revision_id)
    product_revision = ProductRevision.objects.select_for_update().get(
        pk=product_revision_id
    )
    if product_revision.category_revision_id != category_revision_id:
        raise ValidationError("نسخه دسته‌بندی محصول هنگام قفل‌گذاری تغییر کرده است.")

    if scope == "PRODUCT":
        return product_revision

    owner = owner_model.objects.select_for_update().get(pk=owner_revision_id)
    if owner.product_revision_id != product_revision.pk:
        raise ValidationError("نسخه مالک هنگام قفل‌گذاری از نسخه محصول جدا شده است.")
    return owner


def _decimal_value(value):
    if isinstance(value, (float, bool)):
        raise ValidationError("مقدار اعشاری باید به شکل Decimal یا رشته ده‌دهی ارسال شود.")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("مقدار اعشاری معتبر نیست.")
    if not result.is_finite() or result.as_tuple().exponent < -6 or result.copy_abs().adjusted() >= 12:
        raise ValidationError("مقدار باید در محدوده NUMERIC(18,6) و حداکثر شش رقم اعشار باشد.")
    return result


def _owner_category_revision(scope, owner):
    if scope == "PRODUCT":
        return owner.category_revision_id
    if scope == "MODEL":
        return owner.product_revision.category_revision_id
    return owner.product_revision.category_revision_id


def _validate_effective_configuration(*, scope, owner, definition_revision):
    category_revision_id = _owner_category_revision(scope, owner)
    configs = get_effective_category_attributes(category_revision_id=category_revision_id)
    config = next(
        (item for item in configs if item.attribute_definition_id == definition_revision.attribute_definition_id),
        None,
    )
    if config is None or not config.is_enabled:
        raise ValidationError("این ویژگی در دسته‌بندی نسخه محصول فعال نیست.")
    if config.attribute_definition_revision_id != definition_revision.pk:
        raise ValidationError("مقدار باید از نسخه تعریف ویژگی پین‌شده در دسته‌بندی استفاده کند.")
    return config


@transaction.atomic
def set_attribute_value(*, scope, owner_revision_id, attribute_definition_revision_id, actor=None, **payload):
    if scope not in VALUE_MODELS:
        raise ValidationError("دامنه ویژگی معتبر نیست.")
    model, owner_field, _ = VALUE_MODELS[scope]
    owner = _lock_attribute_owner_revision_chain(
        scope=scope, owner_revision_id=owner_revision_id
    )
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=owner)
    if owner.status != "DRAFT":
        raise ValidationError("مقدار فقط برای نسخه پیش‌نویس قابل ثبت یا ویرایش است.")
    definition_revision = AttributeDefinitionRevision.objects.select_related(
        "attribute_definition"
    ).get(pk=attribute_definition_revision_id)
    if definition_revision.status != "PUBLISHED":
        raise ValidationError("نسخه تعریف ویژگی باید منتشرشده باشد.")
    if definition_revision.attribute_definition.scope != scope:
        raise ValidationError("دامنه تعریف ویژگی با مالک مقدار سازگار نیست.")
    config = _validate_effective_configuration(
        scope=scope, owner=owner, definition_revision=definition_revision
    )
    data_type = definition_revision.attribute_definition.data_type
    allowed = {
        "TEXT": {"text_value"},
        "INTEGER": {"integer_value"},
        "DECIMAL": {"decimal_value"},
        "BOOLEAN": {"boolean_value"},
        "DATE": {"date_value"},
        "SINGLE_CHOICE": set(),
        "MULTIPLE_CHOICE": set(),
    }[data_type]
    if set(payload) != allowed:
        raise ValidationError("فیلدهای payload با نوع داده تعریف ویژگی مطابقت ندارند.")
    if "decimal_value" in payload:
        payload["decimal_value"] = _decimal_value(payload["decimal_value"])
    if data_type in ("SINGLE_CHOICE", "MULTIPLE_CHOICE"):
        payload = {}
    value, _ = model.objects.select_for_update().get_or_create(
        **{owner_field: owner, "attribute_definition_revision": definition_revision},
        defaults=payload,
    )
    if payload and any(getattr(value, key) != val for key, val in payload.items()):
        for key, val in payload.items():
            setattr(value, key, val)
        value.save()
    value.full_clean()
    return value


@transaction.atomic
def set_attribute_value_choices(*, scope, value_id, choice_revision_ids, actor=None):
    if scope not in VALUE_MODELS:
        raise ValidationError("دامنه ویژگی معتبر نیست.")
    model, owner_field, choice_owner_field = VALUE_MODELS[scope]
    snapshot = model.objects.get(pk=value_id)
    owner_id = getattr(snapshot, f"{owner_field}_id")
    owner = _lock_attribute_owner_revision_chain(
        scope=scope, owner_revision_id=owner_id
    )
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=owner)
    if owner.status != "DRAFT":
        raise ValidationError("انتخاب‌های نسخه منتشرشده قابل تغییر نیستند.")
    value = model.objects.select_for_update(of=("self",)).select_related(
        "attribute_definition_revision__attribute_definition"
    ).get(pk=value_id)
    if getattr(value, f"{owner_field}_id") != owner.pk:
        raise ValidationError("مالک مقدار هم‌زمان تغییر کرده است؛ عملیات را دوباره انجام دهید.")
    dtype = value.attribute_definition_revision.attribute_definition.data_type
    if dtype not in ("SINGLE_CHOICE", "MULTIPLE_CHOICE"):
        raise ValidationError("این مقدار از نوع انتخابی نیست.")
    ids = list(choice_revision_ids)
    if not ids or len(ids) != len(set(ids)):
        raise ValidationError("حداقل یک گزینه یکتا باید انتخاب شود.")
    if dtype == "SINGLE_CHOICE" and len(ids) != 1:
        raise ValidationError("ویژگی انتخاب تکی دقیقاً یک گزینه می‌پذیرد.")
    max_choices = value.attribute_definition_revision.max_choices
    if max_choices is not None and len(ids) > max_choices:
        raise ValidationError("تعداد گزینه‌های انتخاب‌شده از سقف مجاز بیشتر است.")
    choices = list(AttributeChoiceRevision.objects.select_related(
        "attribute_choice"
    ).filter(pk__in=ids))
    if len(choices) != len(ids):
        raise ValidationError("یک یا چند نسخه گزینه یافت نشد.")
    for choice in choices:
        if (
            choice.status != "PUBLISHED" or not choice.is_active
            or choice.attribute_choice.attribute_definition_id
            != value.attribute_definition_revision.attribute_definition_id
        ):
            raise ValidationError("گزینه باید فعال، منتشرشده و متعلق به همان تعریف ویژگی باشد.")
    config = _validate_effective_configuration(
        scope=scope, owner=owner,
        definition_revision=value.attribute_definition_revision,
    )
    if config.allowed_choice_mode == "RESTRICTED":
        allowed_ids = set(config.allowed_choices.values_list("choice_revision_id", flat=True))
        if not set(ids).issubset(allowed_ids):
            raise ValidationError("یکی از گزینه‌ها خارج از مجموعه مجاز دسته‌بندی است.")
    AttributeValueChoice.objects.filter(**{choice_owner_field: value}).delete()
    AttributeValueChoice.objects.bulk_create([
        AttributeValueChoice(**{choice_owner_field: value}, choice_revision=choice)
        for choice in choices
    ])
    return value


def validate_required_attribute_values(*, scope, owner_revision):
    if scope not in VALUE_MODELS:
        raise ValidationError("دامنه ویژگی معتبر نیست.")
    model, owner_field, choice_owner_field = VALUE_MODELS[scope]
    category_revision_id = _owner_category_revision(scope, owner_revision)
    configs = get_effective_category_attributes(category_revision_id=category_revision_id)
    values = {
        row.attribute_definition_revision.attribute_definition_id: row
        for row in model.objects.filter(**{owner_field: owner_revision}).select_related(
            "attribute_definition_revision"
        )
    }
    missing = []
    for config in configs:
        if not config.is_required or config.attribute_definition.scope != scope:
            continue
        value = values.get(config.attribute_definition_id)
        if value is None or value.attribute_definition_revision_id != config.attribute_definition_revision_id:
            missing.append(config.attribute_definition.code)
            continue
        if config.attribute_definition.data_type in ("SINGLE_CHOICE", "MULTIPLE_CHOICE"):
            if not AttributeValueChoice.objects.filter(**{choice_owner_field: value}).exists():
                missing.append(config.attribute_definition.code)
    if missing:
        raise ValidationError({"required_attributes": "ویژگی‌های اجباری تکمیل نشده‌اند: " + ", ".join(missing)})
