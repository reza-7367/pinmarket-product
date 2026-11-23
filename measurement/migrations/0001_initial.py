# Initial controlled measurement vocabulary for PinMarket.
from decimal import Decimal

from django.db import migrations, models
import django.db.models.deletion
from django.db.models import Q


def seed_measurement_registry(apps, schema_editor):
    Dimension = apps.get_model("measurement", "MeasurementDimension")
    Unit = apps.get_model("measurement", "MeasurementUnit")
    SaleUnitModel = apps.get_model("measurement", "SaleUnit")
    database = schema_editor.connection.alias
    dimensions = {"MASS": "جرم", "VOLUME": "حجم", "LENGTH": "طول", "COUNT": "شمارش"}
    for code, name in dimensions.items():
        Dimension.objects.using(database).get_or_create(code=code, defaults={"name": name})
    units = [
        ("kg", "MASS", "کیلوگرم", "kg", "1", True),
        ("g", "MASS", "گرم", "g", "0.001", False),
        ("L", "VOLUME", "لیتر", "L", "1", True),
        ("mL", "VOLUME", "میلی‌لیتر", "mL", "0.001", False),
        ("m", "LENGTH", "متر", "m", "1", True),
        ("cm", "LENGTH", "سانتی‌متر", "cm", "0.01", False),
        ("mm", "LENGTH", "میلی‌متر", "mm", "0.001", False),
        ("ea", "COUNT", "عدد", "ea", "1", True),
    ]
    for code, dimension_code, name, symbol, factor, is_base in units:
        dimension = Dimension.objects.using(database).get(code=dimension_code)
        unit, _ = Unit.objects.using(database).get_or_create(
            code=code,
            defaults={
                "dimension": dimension, "name": name, "symbol": symbol,
                "to_base_factor": Decimal(factor), "is_base_unit": is_base, "is_active": True,
            },
        )
        SaleUnitModel.objects.using(database).get_or_create(measurement_unit=unit, defaults={"is_active": True})


def unseed_measurement_registry(apps, schema_editor):
    database = schema_editor.connection.alias
    SaleUnitModel = apps.get_model("measurement", "SaleUnit")
    Unit = apps.get_model("measurement", "MeasurementUnit")
    Dimension = apps.get_model("measurement", "MeasurementDimension")
    codes = ("kg", "g", "L", "mL", "m", "cm", "mm", "ea")
    SaleUnitModel.objects.using(database).filter(measurement_unit__code__in=codes).delete()
    Unit.objects.using(database).filter(code__in=codes).delete()
    Dimension.objects.using(database).filter(code__in=("MASS", "VOLUME", "LENGTH", "COUNT")).delete()


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(
            name="MeasurementDimension",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(choices=[("MASS", "جرم"), ("VOLUME", "حجم"), ("LENGTH", "طول"), ("COUNT", "شمارش")], max_length=12, unique=True)),
                ("name", models.CharField(max_length=80)),
            ],
            options={"verbose_name": "بُعد اندازه‌گیری", "verbose_name_plural": "ابعاد اندازه‌گیری", "ordering": ("code",)},
        ),
        migrations.CreateModel(
            name="MeasurementUnit",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(max_length=12, unique=True)),
                ("name", models.CharField(max_length=80)),
                ("symbol", models.CharField(max_length=12)),
                ("to_base_factor", models.DecimalField(decimal_places=12, max_digits=24)),
                ("is_base_unit", models.BooleanField(default=False)),
                ("is_active", models.BooleanField(default=True)),
                ("dimension", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="units", to="measurement.measurementdimension")),
            ],
            options={"verbose_name": "واحد اندازه‌گیری", "verbose_name_plural": "واحدهای اندازه‌گیری", "ordering": ("dimension__code", "code")},
        ),
        migrations.CreateModel(
            name="SaleUnit",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("is_active", models.BooleanField(default=True)),
                ("measurement_unit", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="sale_unit", to="measurement.measurementunit")),
            ],
            options={"verbose_name": "واحد فروش", "verbose_name_plural": "واحدهای فروش", "ordering": ("measurement_unit__dimension__code", "measurement_unit__code")},
        ),
        migrations.AddConstraint(
            model_name="measurementunit",
            constraint=models.CheckConstraint(condition=Q(to_base_factor__gt=Decimal("0")), name="measurement_unit_factor_positive"),
        ),
        migrations.AddConstraint(
            model_name="measurementunit",
            constraint=models.CheckConstraint(condition=Q(is_base_unit=False) | Q(to_base_factor=Decimal("1")), name="measurement_base_factor_is_one"),
        ),
        migrations.AddConstraint(
            model_name="measurementunit",
            constraint=models.UniqueConstraint(fields=("dimension",), condition=Q(is_base_unit=True), name="measurement_one_base_unit_per_dimension"),
        ),
        migrations.RunPython(seed_measurement_registry, unseed_measurement_registry),
    ]
