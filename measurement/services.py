from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import MeasurementDimension, MeasurementUnit, MeasurementUnitRevision


def _actor_or_none(actor):
    return actor if actor is not None and getattr(actor, "is_authenticated", False) else None


def _factor(value):
    if isinstance(value, (float, bool)):
        raise ValidationError({"to_base_factor": "ضریب تبدیل باید با Decimal یا رشته ده‌دهی ارسال شود."})
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({"to_base_factor": "ضریب تبدیل معتبر نیست."})
    if not result.is_finite() or result <= 0:
        raise ValidationError({"to_base_factor": "ضریب تبدیل باید مثبت و متناهی باشد."})
    if result.as_tuple().exponent < -12 or result.copy_abs().adjusted() >= 12:
        raise ValidationError({"to_base_factor": "ضریب تبدیل باید با NUMERIC(24,12) سازگار باشد."})
    return result


@transaction.atomic
def create_measurement_unit(*, dimension_id, code, name, symbol, to_base_factor, is_base_unit=False, actor=None):
    dimension = MeasurementDimension.objects.get(pk=dimension_id)
    unit = MeasurementUnit.objects.create(
        dimension=dimension,
        code=code,
        is_base_unit=is_base_unit,
        is_active=False,
    )
    revision = create_measurement_unit_revision(
        measurement_unit_id=unit.pk,
        name=name,
        symbol=symbol,
        to_base_factor=to_base_factor,
        actor=actor,
    )
    publish_measurement_unit_revision(revision_id=revision.pk, actor=actor)
    unit.refresh_from_db()
    unit.is_active = True
    unit.save(update_fields=("is_active",))
    return unit


@transaction.atomic
def create_measurement_unit_revision(
    *, measurement_unit_id, name, symbol, to_base_factor, actor=None
):
    unit = MeasurementUnit.objects.select_for_update().get(pk=measurement_unit_id)
    revision = MeasurementUnitRevision(
        measurement_unit=unit,
        revision_number=unit.last_revision_number + 1,
        name=name,
        symbol=symbol,
        to_base_factor=_factor(to_base_factor),
        created_by=_actor_or_none(actor),
    )
    revision.full_clean()
    revision.save()
    return revision


@transaction.atomic
def publish_measurement_unit_revision(*, revision_id, actor=None):
    # Match the PostgreSQL trigger's row-lock order: revision row, then unit identity.
    revision = MeasurementUnitRevision.objects.select_for_update().get(pk=revision_id)
    unit = MeasurementUnit.objects.select_for_update().get(pk=revision.measurement_unit_id)
    if revision.status != MeasurementUnitRevision.Status.DRAFT:
        raise ValidationError("فقط نسخه پیش‌نویس قابل انتشار است.")
    current = unit.current_published_revision
    if current and revision.revision_number <= current.revision_number:
        raise ValidationError("شماره نسخه جدید باید از نسخه جاری بزرگ‌تر باشد.")
    revision.status = MeasurementUnitRevision.Status.PUBLISHED
    revision.published_at = timezone.now()
    revision.published_by = _actor_or_none(actor)
    revision.full_clean()
    revision.save(update_fields=("status", "published_at", "published_by"))
    unit.refresh_from_db(fields=("current_published_revision",))
    if unit.current_published_revision_id != revision.pk:
        raise ValidationError("انتشار نسخه نتوانست اشاره‌گر نسخه جاری را به‌روزرسانی کند.")
    return revision


@transaction.atomic
def activate_measurement_unit(*, measurement_unit_id):
    unit = MeasurementUnit.objects.select_for_update().get(pk=measurement_unit_id)
    if not unit.current_published_revision_id:
        raise ValidationError("واحد بدون نسخه منتشرشده قابل فعال‌سازی نیست.")
    unit.is_active = True
    unit.save(update_fields=("is_active",))
    return unit


@transaction.atomic
def deactivate_measurement_unit(*, measurement_unit_id):
    unit = MeasurementUnit.objects.select_for_update().get(pk=measurement_unit_id)
    if unit.is_base_unit:
        raise ValidationError("واحد پایه بُعد اندازه‌گیری قابل غیرفعال‌سازی نیست.")
    unit.is_active = False
    unit.save(update_fields=("is_active",))
    return unit
