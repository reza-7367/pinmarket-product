from django.db import migrations, models
import django.db.models.deletion


def copy_legacy_sale_units(apps, schema_editor):
    LegacySaleUnit = apps.get_model("measurement", "SaleUnit")
    SaleUnit = apps.get_model("commerce", "SaleUnit")
    rows = [
        SaleUnit(
            pk=row.pk,
            measurement_unit_id=row.measurement_unit_id,
            is_active=row.is_active,
        )
        for row in LegacySaleUnit.objects.all().order_by("pk")
    ]
    if rows:
        SaleUnit.objects.bulk_create(rows)


def reverse_copy_legacy_sale_units(apps, schema_editor):
    apps.get_model("commerce", "SaleUnit").objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ("measurement", "0003_base_unit_transition_guard"),
        ("commerce", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="SaleUnit",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("is_active", models.BooleanField(default=True)),
                ("measurement_unit", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="commerce_sale_unit", to="measurement.measurementunit")),
            ],
            options={
                "ordering": ("measurement_unit__dimension__code", "measurement_unit__code"),
            },
        ),
        migrations.RunPython(copy_legacy_sale_units, reverse_copy_legacy_sale_units),
    ]
