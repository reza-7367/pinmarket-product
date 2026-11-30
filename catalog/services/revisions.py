from decimal import Decimal, InvalidOperation
from catalog.services.lifecycle import require_effectively_active
from catalog.services.authorization import require_catalog_permission

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max

from catalog.models import (
    BrandRevision,
    AttributeChoice,
    AttributeChoiceRevision,
    AttributeDefinition,
    AttributeDefinitionRevision,
    Category,
    CategoryRevision,
    Product,
    ProductModel,
    ProductModelRevision,
    ProductRevision,
    ProductVariant,
    ProductVariantRevision,
)


def _actor_or_none(actor):
    return actor if actor is not None and getattr(actor, "is_authenticated", False) else None


def _next_revision_number(queryset):
    return (queryset.aggregate(value=Max("revision_number"))["value"] or 0) + 1


def _quantity(value, field_name):
    if isinstance(value, (float, bool)):
        raise ValidationError({field_name: "مقادیر کمی باید با Decimal یا رشته ده‌دهی ارسال شوند."})
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({field_name: "مقدار کمی معتبر نیست."})
    if not result.is_finite() or result <= 0:
        raise ValidationError({field_name: "مقدار باید مثبت و متناهی باشد."})
    if result.as_tuple().exponent < -6 or result.copy_abs().adjusted() >= 12:
        raise ValidationError({field_name: "مقدار باید در محدوده NUMERIC(18,6) و حداکثر شش رقم اعشار باشد."})
    return result


@transaction.atomic
def create_category(*, actor=None):
    actor = require_catalog_permission(actor, "catalog.edit_draft")
    return Category.objects.create(created_by=actor)


@transaction.atomic
def create_category_revision(*, category_id, name, parent_revision_id=None, description="", actor=None):
    # Parent-edge creation and Category transfer/publication share Category
    # identity locks. Acquire every affected identity in stable PK order before
    # authorization or revision insertion; PostgreSQL repeats this protection
    # in a trigger so direct SQL cannot bypass the serialization point.
    child_category_id = Category.objects.filter(pk=category_id).values_list(
        "pk", flat=True
    ).first()
    if child_category_id is None:
        raise Category.DoesNotExist(category_id)

    parent_category_id = None
    if parent_revision_id is not None:
        parent_category_id = CategoryRevision.objects.filter(
            pk=parent_revision_id
        ).values_list("category_id", flat=True).first()
        if parent_category_id is None:
            raise CategoryRevision.DoesNotExist(parent_revision_id)

    category_ids = sorted(
        {child_category_id}
        | ({parent_category_id} if parent_category_id is not None else set())
    )
    locked_categories = list(
        Category.objects.select_for_update().filter(pk__in=category_ids).order_by("pk")
    )
    categories_by_id = {category.pk: category for category in locked_categories}
    if len(categories_by_id) != len(category_ids):
        raise Category.DoesNotExist("A Category identity required for hierarchy locking does not exist.")
    category = categories_by_id[child_category_id]
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=category)

    parent = None
    if parent_revision_id is not None:
        parent = CategoryRevision.objects.select_related(
            "category", "parent_revision__category"
        ).get(pk=parent_revision_id)
        # The parent identity must still be one of the identities locked above.
        # If an out-of-band legacy writer changed the revision owner between
        # discovery and locking, reject and require a clean retry.
        if parent.category_id not in categories_by_id:
            raise ValidationError("هویت دسته والد هم‌زمان تغییر کرده است؛ عملیات را دوباره انجام دهید.")
        if parent.category_id == category.pk:
            raise ValidationError("یک دسته‌بندی نمی‌تواند والد مستقیم خودش باشد.")
        seen = {category.pk}
        cursor = parent
        while cursor is not None:
            if cursor.category_id in seen:
                raise ValidationError("ساختار دسته‌بندی نمی‌تواند چرخه داشته باشد.")
            seen.add(cursor.category_id)
            cursor = cursor.parent_revision

    revision = CategoryRevision(
        category=category,
        parent_revision=parent,
        revision_number=_next_revision_number(category.revisions.all()),
        name=name.strip(),
        description=description,
        created_by=_actor_or_none(actor),
    )
    revision.full_clean()
    revision.save()
    return revision




@transaction.atomic
def create_attribute_definition(*, code, scope, data_type, actor=None):
    actor = require_catalog_permission(actor, "catalog.edit_draft")
    definition = AttributeDefinition(
        code=code.strip().lower(),
        scope=scope,
        data_type=data_type,
        created_by=_actor_or_none(actor),
    )
    definition.full_clean()
    definition.save()
    return definition


@transaction.atomic
def create_attribute_definition_revision(
    *,
    attribute_definition_id,
    label,
    description="",
    help_text="",
    unit_id=None,
    text_min_length=None,
    text_max_length=None,
    text_pattern="",
    integer_min=None,
    integer_max=None,
    decimal_min=None,
    decimal_max=None,
    date_min=None,
    date_max=None,
    max_choices=None,
    is_filterable=False,
    is_searchable=False,
    display_order=0,
    actor=None,
):
    definition = AttributeDefinition.objects.select_for_update().get(pk=attribute_definition_id)
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=definition)
    unit = None
    unit_revision = None
    if unit_id is not None:
        if definition.data_type != "DECIMAL":
            raise ValidationError({"unit": "واحد اندازه‌گیری فقط برای ویژگی‌های عددی اعشاری مجاز است."})
        from measurement.models import MeasurementUnit, MeasurementUnitRevision
        # Lock the unit identity before reading its current published revision.
        # Published MeasurementUnitRevision rows are immutable; the unit lock
        # serializes pointer changes while this exact revision is pinned.
        unit = MeasurementUnit.objects.select_for_update().get(pk=unit_id)
        if not unit.is_active or not unit.current_published_revision_id:
            raise ValidationError({"unit": "واحد اندازه‌گیری فعال و دارای نسخه منتشرشده جاری لازم است."})
        unit_revision = MeasurementUnitRevision.objects.get(
            pk=unit.current_published_revision_id,
            measurement_unit_id=unit.pk,
        )
        if unit_revision.status != "PUBLISHED":
            raise ValidationError({"unit": "نسخه جاری واحد اندازه‌گیری منتشرشده نیست."})
    revision = AttributeDefinitionRevision(
        attribute_definition=definition,
        revision_number=_next_revision_number(definition.revisions.all()),
        label=label.strip(),
        description=description,
        help_text=help_text,
        unit=unit,
        unit_revision=unit_revision,
        unit_revision_source="EXPLICIT" if unit_revision else None,
        text_min_length=text_min_length,
        text_max_length=text_max_length,
        text_pattern=text_pattern,
        integer_min=integer_min,
        integer_max=integer_max,
        decimal_min=decimal_min,
        decimal_max=decimal_max,
        date_min=date_min,
        date_max=date_max,
        max_choices=max_choices,
        is_filterable=is_filterable,
        is_searchable=is_searchable,
        display_order=display_order,
        created_by=_actor_or_none(actor),
    )
    revision.full_clean()
    revision.save()
    return revision


@transaction.atomic
def create_product(*, category_id, actor=None, command_id=None):
    if settings.CATALOG_SIGNED_PRODUCT_CREATE_ENABLED:
        from catalog.services.signed_product_create import create_product_signed

        if command_id is None:
            raise ValidationError("command_id is required when signed Product creation is enabled.")
        return create_product_signed(category_id=category_id, actor=actor, command_id=command_id)

    category = Category.objects.select_for_update().get(pk=category_id)
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=category)
    return Product.objects.create(category=category, created_by=_actor_or_none(actor))


@transaction.atomic
def create_product_model(*, product_id, actor=None):
    product = Product.objects.select_for_update().get(pk=product_id)
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=product)
    require_effectively_active(product)
    return ProductModel.objects.create(
        product=product,
        created_by=_actor_or_none(actor),
    )


@transaction.atomic
def create_product_variant(*, product_id, sale_unit_id, product_model_id=None, actor=None):
    product = Product.objects.select_for_update().get(pk=product_id)
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=product)
    product_model = None
    if product_model_id is not None:
        product_model = ProductModel.objects.select_for_update().get(pk=product_model_id)
        if product_model.product_id != product.pk:
            raise ValidationError("مدل انتخاب‌شده متعلق به این محصول نیست.")
    require_effectively_active(product)
    if product_model is not None:
        require_effectively_active(product_model)
    variant = ProductVariant(
        product=product,
        product_model=product_model,
        sale_unit_id=sale_unit_id,
        created_by=_actor_or_none(actor),
    )
    variant.full_clean()
    variant.save()
    return variant


@transaction.atomic
def create_product_revision(
    *, product_id, category_revision_id, name, description="", brand_revision_id=None, actor=None
):
    # Publication groups lock all member revision rows before locking the
    # dependent Product identity chain. Acquire the optional BrandRevision
    # lock before the Product identity here as well; the inverse order could
    # deadlock with publication of a draft BrandRevision and a ProductRevision
    # that pins it.
    brand_revision = (
        BrandRevision.objects.select_for_update().get(pk=brand_revision_id)
        if brand_revision_id is not None else None
    )
    product = Product.objects.select_for_update().get(pk=product_id)
    require_effectively_active(product)
    category_revision = CategoryRevision.objects.select_related("category").get(pk=category_revision_id)
    if category_revision.category_id != product.category_id:
        raise ValidationError("نسخه دسته‌بندی انتخاب‌شده با دسته مرجع هویت محصول یکسان نیست.")
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=product)
    revision = ProductRevision(
        product=product,
        category_revision=category_revision,
        brand_revision=brand_revision,
        revision_number=_next_revision_number(product.revisions.all()),
        name=name.strip(),
        description=description,
        created_by=_actor_or_none(actor),
    )
    revision.full_clean()
    revision.save()
    return revision


@transaction.atomic
def create_product_model_revision(
    *,
    product_model_id,
    product_revision_id,
    name,
    model_code="",
    description="",
    actor=None,
):
    product_model = ProductModel.objects.get(pk=product_model_id)
    product_revision = ProductRevision.objects.get(pk=product_revision_id)
    require_effectively_active(product_model, lock=True)
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=product_revision)
    product_model = ProductModel.objects.select_for_update().get(pk=product_model_id)
    if product_revision.product_id != product_model.product_id:
        raise ValidationError("نسخه محصول انتخاب‌شده متعلق به محصول والد این مدل نیست.")
    revision = ProductModelRevision(
        product_model=product_model,
        product_revision=product_revision,
        revision_number=_next_revision_number(product_model.revisions.all()),
        name=name.strip(),
        model_code=model_code.strip(),
        description=description,
        created_by=_actor_or_none(actor),
    )
    revision.full_clean()
    revision.save()
    return revision


@transaction.atomic
def create_product_variant_revision(
    *,
    product_variant_id,
    product_revision_id,
    minimum_quantity,
    sale_increment,
    maximum_quantity=None,
    product_model_revision_id=None,
    name="",
    actor=None,
):
    variant = ProductVariant.objects.get(pk=product_variant_id)
    product_revision = ProductRevision.objects.get(pk=product_revision_id)
    require_effectively_active(variant, lock=True)
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=product_revision)
    variant = ProductVariant.objects.select_for_update().get(pk=product_variant_id)
    sale_unit = variant.sale_unit
    measurement_unit = sale_unit.measurement_unit.__class__.objects.select_for_update().get(
        pk=sale_unit.measurement_unit_id
    )
    sale_unit_revision = measurement_unit.current_published_revision
    if not sale_unit.is_active or not measurement_unit.is_active or not sale_unit_revision:
        raise ValidationError("واحد فروش فعال و دارای نسخه دقیق منتشرشده برای ایجاد نسخه گونه لازم است.")
    if sale_unit_revision.status != "PUBLISHED":
        raise ValidationError("نسخه جاری واحد فروش باید منتشرشده باشد.")
    product_revision = ProductRevision.objects.get(pk=product_revision_id)
    if product_revision.product_id != variant.product_id:
        raise ValidationError("نسخه محصول انتخاب‌شده متعلق به گونه نیست.")
    model_revision = None
    if variant.product_model_id:
        if product_model_revision_id is None:
            raise ValidationError("گونه وابسته به مدل باید نسخه دقیق مدل را مشخص کند.")
        model_revision = ProductModelRevision.objects.get(pk=product_model_revision_id)
        if (
            model_revision.product_model_id != variant.product_model_id
            or model_revision.product_revision_id != product_revision.pk
        ):
            raise ValidationError("نسخه مدل با هویت گونه یا نسخه محصول انتخاب‌شده سازگار نیست.")
    elif product_model_revision_id is not None:
        raise ValidationError("گونه مستقل از مدل نباید نسخه مدل داشته باشد.")

    minimum = _quantity(minimum_quantity, "minimum_quantity")
    increment = _quantity(sale_increment, "sale_increment")
    maximum = None if maximum_quantity is None else _quantity(maximum_quantity, "maximum_quantity")
    if maximum is not None and maximum < minimum:
        raise ValidationError({"maximum_quantity": "حداکثر مقدار نمی‌تواند کمتر از حداقل مقدار باشد."})
    if minimum % increment != 0:
        raise ValidationError({"minimum_quantity": "حداقل مقدار باید مضرب دقیق گام فروش باشد."})
    if maximum is not None and maximum % increment != 0:
        raise ValidationError({"maximum_quantity": "حداکثر مقدار باید مضرب دقیق گام فروش باشد."})

    revision = ProductVariantRevision(
        product_variant=variant,
        product_revision=product_revision,
        product_model_revision=model_revision,
        sale_unit=sale_unit,
        sale_unit_revision=sale_unit_revision,
        sale_unit_revision_source="EXPLICIT",
        revision_number=_next_revision_number(variant.revisions.all()),
        name=name.strip(),
        minimum_quantity=minimum,
        maximum_quantity=maximum,
        sale_increment=increment,
        created_by=_actor_or_none(actor),
    )
    revision.full_clean()
    revision.save()
    return revision


@transaction.atomic
def create_attribute_choice(*, attribute_definition_id, code, actor=None):
    definition = AttributeDefinition.objects.select_for_update().get(pk=attribute_definition_id)
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=definition)
    if definition.data_type not in ("SINGLE_CHOICE", "MULTIPLE_CHOICE"):
        raise ValidationError("گزینه فقط برای ویژگی‌های انتخابی مجاز است.")
    choice = AttributeChoice(
        attribute_definition=definition,
        code=code.strip().lower(),
        created_by=_actor_or_none(actor),
    )
    choice.full_clean()
    choice.save()
    return choice


@transaction.atomic
def create_attribute_choice_revision(
    *, attribute_choice_id, label, description="", is_active=True, actor=None
):
    choice = AttributeChoice.objects.select_for_update().get(pk=attribute_choice_id)
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=choice)
    revision = AttributeChoiceRevision(
        attribute_choice=choice,
        revision_number=_next_revision_number(choice.revisions.all()),
        label=label.strip(),
        description=description,
        is_active=is_active,
        created_by=_actor_or_none(actor),
    )
    revision.full_clean()
    revision.save()
    return revision


@transaction.atomic
def create_category_attribute(
    *,
    category_revision_id,
    attribute_definition_id,
    attribute_definition_revision_id=None,
    is_enabled=True,
    is_required=False,
    is_filterable=False,
    is_searchable=False,
    display_order=0,
    allowed_choice_mode="ALL",
    allowed_choice_revision_ids=(),
    actor=None,
):
    from catalog.models import CategoryAttribute, CategoryAttributeChoice
    from catalog.services.attributes import validate_category_attribute_choice_set
    category_revision = CategoryRevision.objects.select_for_update().get(pk=category_revision_id)
    if category_revision.status != "DRAFT":
        raise ValidationError("تنظیم ویژگی فقط روی نسخه پیش‌نویس دسته‌بندی مجاز است.")
    attribute_definition = AttributeDefinition.objects.select_for_update().get(pk=attribute_definition_id)
    pinned_revision_id = attribute_definition_revision_id or attribute_definition.current_published_revision_id
    if not pinned_revision_id:
        raise ValidationError("ابتدا باید نسخه تعریف ویژگی منتشر شود.")
    pinned_revision = AttributeDefinitionRevision.objects.get(pk=pinned_revision_id)
    if pinned_revision.attribute_definition_id != attribute_definition.pk or pinned_revision.status != "PUBLISHED":
        raise ValidationError("نسخه تعریف ویژگی باید متعلق به همان هویت و منتشرشده باشد.")
    # Scope creation for AttributeDefinition takes identity -> Assignment;
    # keep CategoryAttribute creation in that same order.
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=category_revision)
    config = CategoryAttribute(
        category_revision=category_revision,
        attribute_definition=attribute_definition,
        attribute_definition_revision=pinned_revision,
        is_enabled=is_enabled,
        is_required=is_required,
        is_filterable=is_filterable,
        is_searchable=is_searchable,
        display_order=display_order,
        allowed_choice_mode=allowed_choice_mode,
    )
    config.full_clean()
    config.save()
    choice_ids = list(allowed_choice_revision_ids)
    if allowed_choice_mode == "ALL" and choice_ids:
        raise ValidationError("در حالت همه گزینه‌ها نباید گزینه مشخصی ثبت شود.")
    if allowed_choice_mode == "RESTRICTED" and not choice_ids:
        raise ValidationError("مجموعه محدود باید دست‌کم یک گزینه داشته باشد.")
    revisions = validate_category_attribute_choice_set(
        category_attribute=config, choice_revision_ids=choice_ids
    ) if choice_ids else []
    CategoryAttributeChoice.objects.bulk_create([
        CategoryAttributeChoice(category_attribute=config, choice_revision=r)
        for r in revisions
    ])
    return config
