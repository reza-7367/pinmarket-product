from django.core.management.color import no_style
from django.db import migrations


def noop(apps, schema_editor):
    pass


def restore_commerce_sale_units(apps, schema_editor):
    Source = apps.get_model("catalog", "SaleUnit")
    Target = apps.get_model("commerce", "SaleUnit")
    if Target.objects.exists():
        raise RuntimeError("Commerce SaleUnit rollback target must be empty.")
    rows = list(
        Source.objects.order_by("pk").values_list("pk", "measurement_unit_id", "is_active")
    )
    Target.objects.bulk_create([
        Target(pk=pk, measurement_unit_id=unit_id, is_active=is_active)
        for pk, unit_id, is_active in rows
    ])
    restored = list(
        Target.objects.order_by("pk").values_list("pk", "measurement_unit_id", "is_active")
    )
    if restored != rows:
        raise RuntimeError("Commerce SaleUnit rollback verification failed.")
    for statement in schema_editor.connection.ops.sequence_reset_sql(no_style(), [Target]):
        schema_editor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [
        ("commerce", "0002_saleunit"),
        ("catalog", "0046_catalog_owned_saleunit"),
        ("measurement", "0004_remove_saleunit"),
    ]

    operations = [
        migrations.RunPython(noop, restore_commerce_sale_units),
        migrations.DeleteModel(name="SaleUnit"),
    ]
