from django.core.management.color import no_style
from django.db import migrations, models
import django.db.models.deletion


def copy_commerce_sale_units(apps, schema_editor):
    Source = apps.get_model("commerce", "SaleUnit")
    Target = apps.get_model("catalog", "SaleUnit")
    database = schema_editor.connection.alias
    if Target.objects.using(database).exists():
        raise RuntimeError("Catalog SaleUnit target must be empty before ownership transfer.")
    source_rows = list(
        Source.objects.using(database)
        .order_by("pk")
        .values_list("pk", "measurement_unit_id", "is_active")
    )
    Target.objects.using(database).bulk_create([
        Target(pk=pk, measurement_unit_id=unit_id, is_active=is_active)
        for pk, unit_id, is_active in source_rows
    ])
    target_rows = list(
        Target.objects.using(database)
        .order_by("pk")
        .values_list("pk", "measurement_unit_id", "is_active")
    )
    if target_rows != source_rows:
        raise RuntimeError("Catalog SaleUnit transfer verification failed; source values differ.")
    if len({row[0] for row in source_rows}) != len(source_rows):
        raise RuntimeError("Source SaleUnit primary keys are not unique.")
    if len({row[1] for row in source_rows}) != len(source_rows):
        raise RuntimeError("Source SaleUnit MeasurementUnit references are not unique.")
    for statement in schema_editor.connection.ops.sequence_reset_sql(no_style(), [Target]):
        schema_editor.execute(statement)



def restore_measurement_sale_units(apps, schema_editor):
    Source = apps.get_model("catalog", "SaleUnit")
    Target = apps.get_model("measurement", "SaleUnit")
    database = schema_editor.connection.alias
    if Target.objects.using(database).exists():
        raise RuntimeError("Measurement SaleUnit rollback target must be empty.")
    rows = list(
        Source.objects.using(database)
        .order_by("pk")
        .values_list("pk", "measurement_unit_id", "is_active")
    )
    Target.objects.using(database).bulk_create([
        Target(pk=pk, measurement_unit_id=unit_id, is_active=is_active)
        for pk, unit_id, is_active in rows
    ])
    restored = list(
        Target.objects.using(database)
        .order_by("pk")
        .values_list("pk", "measurement_unit_id", "is_active")
    )
    if restored != rows:
        raise RuntimeError("Measurement SaleUnit rollback verification failed.")
    for statement in schema_editor.connection.ops.sequence_reset_sql(no_style(), [Target]):
        schema_editor.execute(statement)


def reverse_copy_commerce_sale_units(apps, schema_editor):
    database = schema_editor.connection.alias
    apps.get_model("catalog", "SaleUnit").objects.using(database).all().delete()


VARIANT_GUARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_variant_measurement_revision_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    sale_unit_measurement_id bigint;
    sale_unit_active boolean;
    unit_active boolean;
    unit_current_revision_id bigint;
    revision_unit_id bigint;
    revision_status varchar(12);
BEGIN
    SELECT sale_unit.measurement_unit_id, sale_unit.is_active,
           unit.is_active, unit.current_published_revision_id,
           pinned.measurement_unit_id, pinned.status
      INTO sale_unit_measurement_id, sale_unit_active,
           unit_active, unit_current_revision_id,
           revision_unit_id, revision_status
      FROM catalog_saleunit sale_unit
      JOIN measurement_measurementunit unit ON unit.id = sale_unit.measurement_unit_id
      JOIN measurement_measurementunitrevision pinned ON pinned.id = NEW.sale_unit_revision_id
     WHERE sale_unit.id = NEW.sale_unit_id
     FOR UPDATE OF sale_unit, unit;
    IF sale_unit_measurement_id IS NULL OR revision_unit_id IS NULL THEN
        RAISE EXCEPTION 'ProductVariantRevision requires an existing SaleUnit and MeasurementUnitRevision';
    END IF;
    IF revision_unit_id <> sale_unit_measurement_id THEN
        RAISE EXCEPTION 'ProductVariantRevision MeasurementUnitRevision must belong to its SaleUnit MeasurementUnit';
    END IF;
    IF revision_status <> 'PUBLISHED' THEN
        RAISE EXCEPTION 'ProductVariantRevision must pin a published MeasurementUnitRevision';
    END IF;
    IF unit_current_revision_id <> NEW.sale_unit_revision_id THEN
        RAISE EXCEPTION 'New ProductVariantRevision must pin the current published MeasurementUnitRevision';
    END IF;
    IF NOT sale_unit_active OR NOT unit_active THEN
        RAISE EXCEPTION 'New ProductVariantRevision requires an active SaleUnit and MeasurementUnit';
    END IF;
    IF NEW.sale_unit_revision_source NOT IN ('EXPLICIT', 'BACKFILLED_CURRENT_STATE') THEN
        RAISE EXCEPTION 'Invalid ProductVariantRevision measurement pin provenance';
    END IF;
    RETURN NEW;
END;
$$;
"""
OLD_VARIANT_GUARD_SQL = VARIANT_GUARD_SQL.replace("catalog_saleunit", "measurement_saleunit")


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0045_productvariant_commerce_saleunit"),
        ("commerce", "0002_saleunit"),
        ("measurement", "0003_base_unit_transition_guard"),
    ]
    operations = [
        migrations.CreateModel(
            name="SaleUnit",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("is_active", models.BooleanField(default=True)),
                ("measurement_unit", models.OneToOneField(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="catalog_sale_unit",
                    to="measurement.measurementunit",
                )),
            ],
            options={
                "ordering": ("measurement_unit__dimension__code", "measurement_unit__code"),
                "verbose_name": "واحد فروش",
                "verbose_name_plural": "واحدهای فروش",
            },
        ),
        migrations.RunPython(copy_commerce_sale_units, reverse_copy_commerce_sale_units),
        migrations.AlterField(
            model_name="productvariant",
            name="sale_unit",
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="catalog_variants", to="catalog.saleunit"),
        ),
        migrations.AlterField(
            model_name="productvariantrevision",
            name="sale_unit",
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="catalog_variant_revisions", to="catalog.saleunit"),
        ),
        # On rollback, restore the legacy Measurement SaleUnit rows before
        # reversing ProductVariantRevision.sale_unit back to that table.
        migrations.RunPython(migrations.RunPython.noop, restore_measurement_sale_units),
        migrations.RunSQL(VARIANT_GUARD_SQL, OLD_VARIANT_GUARD_SQL),
    ]
