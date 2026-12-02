from django.db import migrations, models
import django.db.models.deletion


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
    ]
