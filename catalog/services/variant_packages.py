from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max

from catalog.services.lifecycle import require_effectively_active
from catalog.services.authorization import require_catalog_permission

from catalog.models import (
    PackageType, ProductVariant, ProductVariantRevision,
    VariantPackage, VariantPackageRevision,
)


def _actor_or_none(actor):
    return actor if actor is not None and getattr(actor, "is_authenticated", False) else None


def _positive_quantity(value):
    if isinstance(value, (float, bool)):
        raise ValidationError({"quantity": "مقدار باید با Decimal یا رشته ده‌دهی ارسال شود."})
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({"quantity": "مقدار بسته معتبر نیست."})
    if not result.is_finite() or result <= 0:
        raise ValidationError({"quantity": "مقدار بسته باید مثبت و متناهی باشد."})
    if result.as_tuple().exponent < -6 or result.copy_abs().adjusted() >= 12:
        raise ValidationError({"quantity": "مقدار باید در محدوده NUMERIC(18,6) و حداکثر شش رقم اعشار باشد."})
    return result


def _next_revision_number(queryset):
    return (queryset.aggregate(value=Max("revision_number"))["value"] or 0) + 1


@transaction.atomic
def create_package_type(*, code, name, actor=None):
    actor = require_catalog_permission(actor, "catalog.edit_draft")
    item = PackageType(
        code=(code or "").strip().lower(),
        name=(name or "").strip(),
        created_by=_actor_or_none(actor),
    )
    item.full_clean()
    item.save()
    return item


@transaction.atomic
def create_variant_package(*, product_variant_id, actor=None):
    variant = ProductVariant.objects.get(pk=product_variant_id)
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=variant, lock=False)
    require_effectively_active(variant, lock=True)
    variant = ProductVariant.objects.select_for_update().get(pk=product_variant_id)
    # Final permission check after Product -> Model -> Variant locks.
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=variant)
    return VariantPackage.objects.create(product_variant=variant, created_by=_actor_or_none(actor))


@transaction.atomic
def create_variant_package_revision(
    *, variant_package_id, product_variant_revision_id, package_type_id,
    name, packaging_level, quantity, description="", actor=None,
):
    # The pinned ProductVariantRevision must already be PUBLISHED and is
    # immutable. Read it without a row lock, then lock the shared Product ->
    # Model -> Variant chain and VariantPackage identity before final auth.
    variant_revision = ProductVariantRevision.objects.get(pk=product_variant_revision_id)
    package_variant_id = VariantPackage.objects.values_list(
        "product_variant_id", flat=True
    ).get(pk=variant_package_id)
    if variant_revision.product_variant_id != package_variant_id:
        raise ValidationError("نسخه مرجع انتخاب‌شده متعلق به گونه این بسته نیست.")
    variant = ProductVariant.objects.get(pk=package_variant_id)
    require_effectively_active(variant, lock=True)
    variant = ProductVariant.objects.select_for_update().get(pk=package_variant_id)
    package = VariantPackage.objects.select_for_update().get(pk=variant_package_id)
    # Revalidate the immutable pin and owner association after identity locks.
    variant_revision = ProductVariantRevision.objects.get(pk=product_variant_revision_id)
    if package.product_variant_id != variant.pk or variant_revision.product_variant_id != package.product_variant_id:
        raise ValidationError("نسخه مرجع انتخاب‌شده متعلق به گونه این بسته نیست.")
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=variant_revision)
    package_type = PackageType.objects.select_for_update().get(pk=package_type_id)
    if variant_revision.status != "PUBLISHED":
        raise ValidationError("نسخه دقیق گونه باید پیش از ایجاد نسخه بسته منتشر شده باشد.")
    if not package_type.is_active:
        raise ValidationError({"package_type": "نوع بسته‌بندی غیرفعال است."})
    revision = VariantPackageRevision(
        variant_package=package,
        product_variant_revision=variant_revision,
        package_type=package_type,
        revision_number=_next_revision_number(package.revisions.all()),
        name=(name or "").strip(),
        packaging_level=packaging_level,
        quantity=_positive_quantity(quantity),
        description=description,
        created_by=_actor_or_none(actor),
    )
    revision.full_clean()
    revision.save()
    return revision


