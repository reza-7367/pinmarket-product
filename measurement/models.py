from decimal import Decimal, InvalidOperation, localcontext

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class MeasurementDimension(models.Model):
    class Code(models.TextChoices):
        MASS = "MASS", "جرم"
        VOLUME = "VOLUME", "حجم"
        LENGTH = "LENGTH", "طول"
        COUNT = "COUNT", "شمارش"

    code = models.CharField(max_length=12, choices=Code.choices, unique=True)
    name = models.CharField(max_length=80)

    class Meta:
        ordering = ("code",)
        verbose_name = "بُعد اندازه‌گیری"
        verbose_name_plural = "ابعاد اندازه‌گیری"

    def save(self, *args, **kwargs):
        if self.pk:
            old_code = type(self).objects.filter(pk=self.pk).values_list("code", flat=True).first()
            if old_code is not None and old_code != self.code:
                raise ValidationError("کد هویتی بُعد اندازه‌گیری پس از ایجاد قابل تغییر نیست.")
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class MeasurementUnit(models.Model):
    dimension = models.ForeignKey(MeasurementDimension, on_delete=models.PROTECT, related_name="units")
    code = models.CharField(max_length=12, unique=True)
    is_base_unit = models.BooleanField(default=False)
    is_active = models.BooleanField(default=False)
    last_revision_number = models.PositiveIntegerField(default=0, editable=False)
    current_published_revision = models.ForeignKey(
        "measurement.MeasurementUnitRevision",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        ordering = ("dimension__code", "code")
        constraints = [
            models.UniqueConstraint(
                fields=("dimension",),
                condition=Q(is_base_unit=True),
                name="measurement_one_base_unit_per_dimension",
            ),
        ]
        verbose_name = "هویت واحد اندازه‌گیری"
        verbose_name_plural = "هویت واحدهای اندازه‌گیری"

    @property
    def current_revision(self):
        return self.current_published_revision

    def save(self, *args, **kwargs):
        original = None
        if self.pk:
            original = type(self).objects.filter(pk=self.pk).values(
                "dimension_id", "code", "is_base_unit",
                "last_revision_number", "current_published_revision_id", "is_active",
            ).first()
            if original and (
                original["dimension_id"] != self.dimension_id
                or original["code"] != self.code
                or original["is_base_unit"] != self.is_base_unit
            ):
                raise ValidationError("بُعد، کد و وضعیت واحد پایه پس از ایجاد هویت واحد قابل تغییر نیست.")
            if original:
                # The database advances this counter after each revision insert.
                # Refresh it before a full model save so a stale instance cannot rewind it.
                self.last_revision_number = original["last_revision_number"]
                self.current_published_revision_id = original["current_published_revision_id"]
        if (
            original
            and original["is_base_unit"]
            and original["is_active"]
            and not self.is_active
        ):
            raise ValidationError("واحد پایه یک بُعد قابل غیرفعال‌سازی نیست.")
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.code


class MeasurementUnitRevision(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "پیش‌نویس"
        PUBLISHED = "PUBLISHED", "منتشرشده"

    measurement_unit = models.ForeignKey(
        MeasurementUnit,
        on_delete=models.PROTECT,
        related_name="revisions",
    )
    revision_number = models.PositiveIntegerField()
    name = models.CharField(max_length=80)
    symbol = models.CharField(max_length=12)
    to_base_factor = models.DecimalField(max_digits=24, decimal_places=12)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        ordering = ("measurement_unit_id", "revision_number")
        constraints = [
            models.UniqueConstraint(
                fields=("measurement_unit", "revision_number"),
                name="measurement_unit_revision_number_uniq",
            ),
            models.CheckConstraint(
                condition=Q(revision_number__gt=0),
                name="measurement_unit_revision_number_positive",
            ),
            models.CheckConstraint(
                condition=Q(to_base_factor__gt=0),
                name="measurement_revision_factor_positive",
            ),
            models.CheckConstraint(
                condition=Q(status="DRAFT", published_at__isnull=True, published_by__isnull=True)
                | Q(status="PUBLISHED", published_at__isnull=False),
                name="measurement_revision_publish_timestamp",
            ),
        ]
        verbose_name = "نسخه واحد اندازه‌گیری"
        verbose_name_plural = "نسخه‌های واحد اندازه‌گیری"

    def clean(self):
        super().clean()
        self.name = (self.name or "").strip()
        self.symbol = (self.symbol or "").strip()
        if not self.name:
            raise ValidationError({"name": "نام واحد اندازه‌گیری الزامی است."})
        if not self.symbol:
            raise ValidationError({"symbol": "نماد واحد اندازه‌گیری الزامی است."})
        if self.to_base_factor is None or self.to_base_factor <= 0:
            raise ValidationError({"to_base_factor": "ضریب تبدیل باید مثبت باشد."})
        if self.measurement_unit_id and self.measurement_unit.is_base_unit:
            if self.to_base_factor != Decimal("1"):
                raise ValidationError({"to_base_factor": "ضریب تبدیل واحد پایه باید دقیقاً یک باشد."})
        if self.status == self.Status.DRAFT and (self.published_at or self.published_by_id):
            raise ValidationError("نسخه پیش‌نویس نباید اطلاعات انتشار داشته باشد.")
        if self.status == self.Status.PUBLISHED and self.published_at is None:
            raise ValidationError("نسخه منتشرشده باید زمان انتشار داشته باشد.")

    def save(self, *args, **kwargs):
        self.full_clean()
        if self.pk:
            original = type(self).objects.filter(pk=self.pk).values("status").first()
            if original and original["status"] == self.Status.PUBLISHED:
                raise ValidationError("نسخه منتشرشده واحد اندازه‌گیری تغییرناپذیر است.")
            immutable = type(self).objects.filter(pk=self.pk).values(
                "measurement_unit_id", "revision_number", "created_by_id", "created_at"
            ).first()
            if immutable and (
                immutable["measurement_unit_id"] != self.measurement_unit_id
                or immutable["revision_number"] != self.revision_number
                or immutable["created_by_id"] != self.created_by_id
                or immutable["created_at"] != self.created_at
            ):
                raise ValidationError("مالک، شماره نسخه و اطلاعات ایجاد پس از ثبت قابل تغییر نیستند.")
        elif self.status != self.Status.DRAFT:
            raise ValidationError("نسخه واحد باید ابتدا به‌صورت پیش‌نویس ایجاد شود.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.status == self.Status.PUBLISHED:
            raise ValidationError("نسخه منتشرشده واحد اندازه‌گیری قابل حذف نیست.")
        if self.measurement_unit.current_published_revision_id == self.pk:
            raise ValidationError("نسخه جاری واحد اندازه‌گیری قابل حذف نیست.")
        return super().delete(*args, **kwargs)

    def convert_value_to(self, value, target_revision):
        if not isinstance(target_revision, MeasurementUnitRevision):
            raise TypeError("target_revision must be a MeasurementUnitRevision instance")
        if self.status != self.Status.PUBLISHED or target_revision.status != self.Status.PUBLISHED:
            raise ValidationError("تبدیل فقط با نسخه‌های منتشرشده واحد اندازه‌گیری مجاز است.")
        if self.measurement_unit.dimension_id != target_revision.measurement_unit.dimension_id:
            raise ValidationError("تبدیل بین ابعاد اندازه‌گیری متفاوت مجاز نیست.")
        if isinstance(value, (float, bool)):
            raise TypeError("Measurement quantities must not use float or bool.")
        try:
            quantity = value if isinstance(value, Decimal) else Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            raise ValidationError("مقدار اندازه‌گیری معتبر نیست.")
        if not quantity.is_finite():
            raise ValidationError("مقدار اندازه‌گیری باید متناهی باشد.")
        if quantity.as_tuple().exponent < -6 or (
            quantity and quantity.copy_abs().adjusted() >= 12
        ):
            raise ValidationError(
                "مقدار باید با دقت حداکثر شش رقم اعشار و دامنه NUMERIC(18,6) سازگار باشد."
            )
        with localcontext() as context:
            context.prec = 60
            return quantity * self.to_base_factor / target_revision.to_base_factor

    def __str__(self):
        return f"{self.name} ({self.symbol}) · r{self.revision_number}"


class SaleUnit(models.Model):
    measurement_unit = models.OneToOneField(
        MeasurementUnit,
        on_delete=models.PROTECT,
        related_name="sale_unit",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("measurement_unit__dimension__code", "measurement_unit__code")
        verbose_name = "واحد فروش"
        verbose_name_plural = "واحدهای فروش"

    def save(self, *args, **kwargs):
        if self.pk:
            original_unit_id = type(self).objects.filter(pk=self.pk).values_list(
                "measurement_unit_id", flat=True
            ).first()
            if original_unit_id is not None and original_unit_id != self.measurement_unit_id:
                raise ValidationError("هویت واحد اندازه‌گیریِ واحد فروش پس از ایجاد قابل تغییر نیست.")
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.measurement_unit.code
