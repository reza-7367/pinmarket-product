from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class SaleUnit(models.Model):
    measurement_unit = models.OneToOneField(
        "measurement.MeasurementUnit",
        on_delete=models.PROTECT,
        related_name="commerce_sale_unit",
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


class StoreProduct(models.Model):
    store = models.ForeignKey(
        "stores.Store", on_delete=models.PROTECT, related_name="commerce_products"
    )
    product_variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.PROTECT, related_name="store_products"
    )
    title = models.CharField(max_length=250, blank=True)
    description = models.TextField(blank=True)
    sku = models.CharField(max_length=100, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("store_id", "product_variant_id", "id")
        constraints = [
            models.UniqueConstraint(
                fields=("store", "product_variant"),
                name="commerce_store_product_store_variant_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=("store", "is_active"), name="commerce_store_product_active_idx"),
            models.Index(fields=("product_variant", "is_active"), name="commerce_store_product_variant_idx"),
        ]

    def __str__(self):
        return self.title or f"StoreProduct #{self.pk}"


class StoreOffer(models.Model):
    class Availability(models.TextChoices):
        ACTIVE = "ACTIVE", "قابل فروش"
        INACTIVE = "INACTIVE", "غیرفعال"
        RETIRED = "RETIRED", "بازنشسته"

    store_product = models.ForeignKey(
        StoreProduct, on_delete=models.PROTECT, related_name="offers"
    )
    title = models.CharField(max_length=250, blank=True)
    price_toman = models.BigIntegerField()
    availability = models.CharField(
        max_length=12, choices=Availability.choices, default=Availability.ACTIVE
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("store_product_id", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(price_toman__gte=0),
                name="commerce_store_offer_price_toman_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(availability__in=["ACTIVE", "INACTIVE", "RETIRED"]),
                name="commerce_store_offer_availability_valid",
            ),
        ]
        indexes = [
            models.Index(fields=("store_product", "availability"), name="commerce_offer_product_avail_idx"),
        ]

    @property
    def is_purchasable(self):
        return self.availability == self.Availability.ACTIVE and self.store_product.is_active

    def __str__(self):
        return self.title or f"StoreOffer #{self.pk}"


class CommercialPackage(models.Model):
    store_offer = models.ForeignKey(
        StoreOffer, on_delete=models.PROTECT, related_name="commercial_packages"
    )
    variant_package = models.ForeignKey(
        "catalog.VariantPackage",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="commercial_packages",
    )
    name = models.CharField(max_length=150)
    conversion_factor = models.DecimalField(max_digits=18, decimal_places=6)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("store_offer_id", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(conversion_factor__gt=0),
                name="commerce_package_conversion_positive",
            ),
        ]

    def clean(self):
        super().clean()
        if self.conversion_factor is None or self.conversion_factor <= 0:
            raise ValidationError({"conversion_factor": "ضریب تبدیل باید مثبت باشد."})
        if self.variant_package_id and self.store_offer_id:
            variant_id = self.store_offer.store_product.product_variant_id
            if self.variant_package.product_variant_id != variant_id:
                raise ValidationError(
                    {"variant_package": "بسته کاتالوگ باید متعلق به همان ProductVariant باشد."}
                )

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class Inventory(models.Model):
    store_product = models.OneToOneField(
        StoreProduct, on_delete=models.PROTECT, related_name="inventory"
    )
    quantity = models.DecimalField(max_digits=18, decimal_places=6, default=Decimal("0"))
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gte=0),
                name="commerce_inventory_quantity_nonnegative",
            ),
        ]


class InventoryMovement(models.Model):
    class MovementType(models.TextChoices):
        OPENING_BALANCE = "OPENING_BALANCE", "موجودی افتتاحیه"
        SALE = "SALE", "فروش"
        RETURN = "RETURN", "مرجوعی"
        ADJUSTMENT = "ADJUSTMENT", "اصلاح"

    inventory = models.ForeignKey(
        Inventory, on_delete=models.PROTECT, related_name="movements"
    )
    movement_type = models.CharField(max_length=20, choices=MovementType.choices)
    quantity_delta = models.DecimalField(max_digits=18, decimal_places=6)
    source_type = models.CharField(max_length=80)
    source_id = models.CharField(max_length=100)
    idempotency_key = models.CharField(max_length=160, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=~Q(quantity_delta=0),
                name="commerce_inventory_movement_delta_nonzero",
            ),
        ]
        indexes = [
            models.Index(fields=("inventory", "created_at"), name="commerce_inventory_movement_inventory_time_idx"),
            models.Index(fields=("source_type", "source_id"), name="commerce_inventory_movement_source_idx"),
        ]

    def __str__(self):
        return f"{self.movement_type} {self.quantity_delta} · {self.inventory_id}"
